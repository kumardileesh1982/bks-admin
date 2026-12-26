"""Member search, profile and payments for the staff screens."""
import base64
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import models as m
from .auth import require, require_any
from .deps import get_db
from .pay import METHODS, Part, read, words  # noqa: F401
from .services import (BillingError, DuplicatePayment, apply_expired_holds, audit, balance, next_receipt_no, outstanding, paid_up_to,
                       preview_payment, receive_payment, unpaid_periods)

router = APIRouter()


def today() -> date:
    return datetime.now(ZoneInfo("Asia/Bahrain")).date()


def get_member(s: Session, number: str) -> m.Member:
    member = s.scalar(select(m.Member).where(m.Member.member_number == number))
    if member is None:
        raise HTTPException(404, "No such member")
    if member.status == "on_hold" and apply_expired_holds(s, today()):
        s.commit()
    return member


def mask(cpr: str | None) -> str | None:
    return None if not cpr else "•" * max(len(cpr) - 3, 0) + cpr[-3:]


@router.get("/members/search")
def search(q: str = "", _: m.User = Depends(require("members.view")), s: Session = Depends(get_db)):
    q = q.strip()
    if len(q) < 2:
        return []
    like = f"%{q}%"
    cond = [m.Member.member_number.like(q + "%"), m.Member.old_member_number.ilike(q + "%"), m.Member.name.ilike(like)]
    digits = "".join(c for c in q if c.isdigit())
    if q.isdigit() and q[-1] != "0":  # the number of a spouse or child finds the main member
        cond.append((m.Member.member_number == q[:-1] + "0") & m.Member.id.in_(select(m.FamilyMember.member_id).where(m.FamilyMember.active, m.FamilyMember.digit == int(q[-1]))))
    if len(digits) >= 4:
        cond.append(m.Member.mobile.like(f"%{digits}%"))
    rows = s.scalars(select(m.Member).where(or_(*cond)).order_by(m.Member.name).limit(20))
    return [{"member_number": r.member_number, "old_member_number": r.old_member_number, "name": r.name,
             "mobile": r.mobile, "status": r.status} for r in rows]


def _photo(s: Session, member_id: int) -> str | None:
    row = s.get(m.Photo, (member_id, "member"))
    return "data:image/jpeg;base64," + base64.b64encode(row.data).decode() if row else None


@router.get("/members/{member_number}")
def profile(member_number: str, photo: bool = False, user: m.User = Depends(require("members.view")), s: Session = Depends(get_db)):
    member = get_member(s, member_number)
    day = today()
    dues = outstanding(s, member, day)
    subs = []
    for sub in member.subscriptions:
        rows = [{"start": p.start_date, "end": p.end_date, "balance": str(balance(p)), "due": p.start_date <= day,
                 "waived": p.waived} for p in unpaid_periods(sub)[:6]]
        subs.append({"code": sub.key, "name": sub.label, "paid_up_to": paid_up_to(sub),
                     "due_now": str(dues["by_subscription"][sub.key]), "unpaid_periods": rows, "family_id": sub.family_id, "ended_on": sub.ended_on})
    s.commit()  # periods that have started are saved
    return {"member_number": member.member_number, "old_member_number": member.old_member_number, "title": member.title,
            "photo": _photo(s, member.id) if photo else None, "name": member.name, "status": member.status, "mobile": member.mobile, "email": member.email,
            "company_name": member.company_name, "profession": member.profession, "designation": member.designation,
            "date_joined": member.date_joined, "cpr_masked": mask(member.cpr), "as_of": day,
            "total_due": str(dues["total"]), "subscriptions": subs}


@router.get("/members/{member_number}/payment-preview")
def payment_preview(member_number: str, months: int = 1, codes: str = "", _: m.User = Depends(require("payments.receive")),
                    s: Session = Depends(get_db)):
    if not 0 <= months <= 60:
        raise HTTPException(422, "Months must be between 1 and 60, or 0 for everything outstanding")
    member = get_member(s, member_number)
    try:
        result = preview_payment(s, member, months, [c for c in codes.split(",") if c] or None, today())
    except BillingError as e:
        raise HTTPException(422, str(e))
    finally:
        s.rollback()  # a preview never saves anything
    return result


class PaymentIn(BaseModel):
    months: int = Field(ge=0, le=60)  # 0: everything outstanding
    codes: list[str]
    method: str | None = None
    parts: list[Part] | None = Field(None, max_length=6)  # one or more methods; more than one is a split payment
    force: bool = False


@router.post("/members/{member_number}/payments", status_code=201)
def pay(member_number: str, body: PaymentIn, request: Request, tasks: BackgroundTasks, user: m.User = Depends(require("payments.receive")), s: Session = Depends(get_db)):
    from .api_messages import after_payment  # here, because messages need this module
    member = get_member(s, member_number)
    # One payment at a time for a member: a double click or two desks cannot pay the same months twice.
    s.execute(select(m.Member.id).where(m.Member.id == member.id).with_for_update())
    day = today()
    try:
        amount = preview_payment(s, member, body.months, body.codes, day)["amount_due"]
        how = read(s, body.parts, body.method, Decimal(amount))
        payment = receive_payment(s, member, amount, how["method"], day, next_receipt_no(s, day), user.username, split=how["split"], account_id=how["account_id"],
                                  months=body.months, codes=body.codes, force=body.force)
    except DuplicatePayment as e:
        s.rollback()
        raise HTTPException(409, str(e))
    except BillingError as e:
        s.rollback()
        raise HTTPException(422, str(e))
    except IntegrityError:  # another desk took this receipt number at the same moment
        s.rollback()
        raise HTTPException(503, "Another payment was saved at the same moment. Nothing was saved here. Please press again.")
    s.commit()
    emailed = after_payment(s, payment, request, tasks, user.username)
    return {"emailed": emailed, "receipt_no": payment.receipt_no, "amount": str(payment.amount), "method": words(payment), "paid_on": day,
            "paid_up_to": {x.key: paid_up_to(x) for x in member.subscriptions}}


# ---- wishes and payment history -------------------------------------------
class Wishes(BaseModel):
    celebrate: str | None = Field(None, pattern=r"^\d\d-\d\d$")  # MM-DD, when it is not the date of birth
    date_of_wedding: date | None = None
    no_wishes: bool = False


def wishes_of(member: m.Member) -> dict:
    return {"celebrate": member.celebrate, "date_of_wedding": member.date_of_wedding, "no_wishes": member.no_wishes, "date_of_birth": member.date_of_birth}


def save_wishes(s: Session, member: m.Member, body: Wishes, who: str):
    if body.celebrate:
        try:
            date(2000, int(body.celebrate[:2]), int(body.celebrate[3:]))
        except ValueError:
            raise HTTPException(422, "This day is not in the calendar")
    if body.date_of_wedding and body.date_of_wedding > today():
        raise HTTPException(422, "The wedding date is after today")
    look = lambda: {k: str(getattr(member, k)) for k in ("celebrate", "date_of_wedding", "no_wishes")}
    before = look()
    member.celebrate, member.date_of_wedding, member.no_wishes = body.celebrate, body.date_of_wedding, body.no_wishes
    if look() != before:
        audit(s, who, "member", member.id, "wishes", before=before, after=look())
    s.commit()


@router.get("/members/{member_number}/wishes")
def wishes(member_number: str, user: m.User = Depends(require("members.view")), s: Session = Depends(get_db)):
    return wishes_of(get_member(s, member_number))


@router.put("/members/{member_number}/wishes")
def put_wishes(member_number: str, body: Wishes, user: m.User = Depends(require("members.edit")), s: Session = Depends(get_db)):
    save_wishes(s, get_member(s, member_number), body, user.username)
    return {"ok": True}


@router.get("/members/{member_number}/history")
def payment_history(member_number: str, user: m.User = Depends(require_any("payments.receive", "billing.view", "reports.view", "members.edit")), s: Session = Depends(get_db)):
    """Every payment of the member, newest first. Each one opens its receipt."""
    from .api_receipts import token  # here, because receipts need this module
    member = get_member(s, member_number)
    rows = s.scalars(select(m.Payment).where(m.Payment.member_id == member.id).order_by(m.Payment.paid_on.desc(), m.Payment.id.desc()).limit(500)).all()
    gone = {p.reverses_id for p in rows if p.reverses_id}
    span = {i: (a, b) for i, a, b in s.execute(select(m.Allocation.payment_id, func.min(m.Period.start_date), func.max(m.Period.end_date)).join(m.Period, m.Period.id == m.Allocation.period_id)
                                               .where(m.Allocation.payment_id.in_([p.id for p in rows])).group_by(m.Allocation.payment_id))} if rows else {}
    return [{"receipt_no": p.receipt_no, "day": p.paid_on, "about": p.about or "Subscription", "from": span.get(p.id, (None, None))[0], "to": span.get(p.id, (None, None))[1], "amount": f"{p.amount:.3f}",
             "method": words(p), "returned": p.id in gone or p.reverses_id is not None, "url": f"/static/receipt.html#no={p.receipt_no}&t={token(p.receipt_no)}"} for p in rows]
