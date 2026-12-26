"""Approval by another person: payment vouchers and new members. The person who entered it can never approve it."""
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import models as m
from .api_members import get_member, today
from .auth import current_user, require
from .deps import get_db
from .permissions import allowed
from .services import add_subscription, audit, set_member_status

router = APIRouter()
NEED = {"voucher": "vouchers.approve", "member": "members.approve", "payment": "payments.approve", "request": "members.requests"}  # payment and request: sent from the BKS Elite app
SETTING = {"voucher": "approve_vouchers", "member": "approve_members"}


def is_on(s: Session, kind: str) -> bool:
    row = s.get(m.Setting, SETTING[kind])
    return row is None or row.value != "0"


def needed(s: Session, kind: str, user: m.User) -> bool:
    """A full admin adds members without approval. A voucher always needs a second person."""
    return is_on(s, kind) and not (kind == "member" and allowed(user, "*"))


def approvers(s: Session, kind: str, but: str) -> list[m.User]:
    return [u for u in s.scalars(select(m.User).where(m.User.active).order_by(m.User.full_name)) if u.username != but and allowed(u, NEED[kind])]


def ask(s: Session, kind: str, ref_id: int, user: m.User, approver: str | None, data: dict | None = None) -> m.Approval:
    people = approvers(s, kind, user.username)
    if approver and approver not in {u.username for u in people}:
        raise HTTPException(422, "Choose the approver from the list")
    if not people:
        raise HTTPException(409, "Nobody else can approve this yet. The admin gives the permission in Staff logins, or switches the approval off in Settings.")
    a = m.Approval(kind=kind, ref_id=ref_id, asked_by=user.username, asked_on=today(), approver=approver or None, data=data)
    s.add(a)
    return a


def may_decide(user: m.User, a: m.Approval) -> bool:
    return (a.status == "pending" and user.username != a.asked_by and allowed(user, NEED[a.kind])
            and (a.approver in (None, user.username) or allowed(user, "*")))  # the admin can help when the chosen person is away


def find(s: Session, kind: str, ref_id: int) -> m.Approval | None:
    return s.scalar(select(m.Approval).where(m.Approval.kind == kind, m.Approval.ref_id == ref_id).order_by(m.Approval.id.desc()).limit(1))


def not_approved(kind: str):
    """The ids that are waiting or refused, for a query."""
    return select(m.Approval.ref_id).where(m.Approval.kind == kind, m.Approval.status != "approved")


def names(s: Session) -> dict[str, str]:
    return dict(s.execute(select(m.User.username, m.User.full_name)).all())


def state(a: m.Approval | None, who: dict[str, str], user: m.User | None = None) -> dict | None:
    if a is None:
        return None
    return {"id": a.id, "status": a.status, "by": who.get(a.asked_by, a.asked_by), "on": a.asked_on, "asked": who.get(a.approver, a.approver) if a.approver else None,
            "decided_by": who.get(a.decided_by, a.decided_by) if a.decided_by else None, "decided_on": a.decided_on, "note": a.note, "can": bool(user and may_decide(user, a)),
            "mine": bool(user and user.username == a.asked_by)}


def waiting(s: Session, user: m.User) -> int:
    """How many this person can decide now."""
    return sum(may_decide(user, a) for a in s.scalars(select(m.Approval).where(m.Approval.status == "pending")))


@router.get("/approvals/people")
def people(kind: Literal["voucher", "member"], user: m.User = Depends(current_user), s: Session = Depends(get_db)):
    if not allowed(user, {"voucher": "vouchers.create", "member": "members.edit"}[kind]):
        raise HTTPException(403, "This is not in your permissions")
    return {"needed": needed(s, kind, user), "people": [{"username": u.username, "name": u.full_name, "title": u.title or ("" if u.role == "custom" else u.role.replace("_", " "))} for u in approvers(s, kind, user.username)]}


@router.get("/approvals/count")
def count(user: m.User = Depends(current_user), s: Session = Depends(get_db)):
    """The number on the menu."""
    return {"waiting": 0 if user.must_change_password else waiting(s, user)}


@router.get("/approvals")
def listing(kind: Literal["voucher", "member", "payment", "request"], status: Literal["pending", "approved", "refused"] = "pending", user: m.User = Depends(current_user), s: Session = Depends(get_db)):
    if user.must_change_password:
        raise HTTPException(403, "Change your password first")
    every, who, out = allowed(user, NEED[kind]), names(s), []
    q = select(m.Approval).where(m.Approval.kind == kind, m.Approval.status == status).order_by(m.Approval.id.desc()).limit(200)
    for a in s.scalars(q if every else q.where(m.Approval.asked_by == user.username)):
        row = state(a, who, user)
        if kind in ("payment", "request"):
            if kind == "payment":
                from .api_online_pay import row_of
            else:
                from .api_my_details import row_of
            more = row_of(s, a)
            if more is None:
                continue
            row.update(more)
        elif kind == "voucher":
            v = s.get(m.Voucher, a.ref_id)
            if v is None or v.cancelled and status == "pending":
                continue
            row.update(number=v.number, day=v.paid_on, name=v.pay_to, about=v.about, amount=f"{v.amount:.3f}", lines=v.lines or [], cancelled=v.cancelled, link=_link(v.number))
        else:
            x = s.get(m.Member, a.ref_id)
            if x is None:
                continue
            row.update(number=x.member_number, name=x.name, mobile=x.mobile, email=x.email, joined=x.date_joined, company=x.company_name, proposed_by=x.proposed_by, seconded_by=x.seconded_by,
                       fee=(a.data or {}).get("fee"))
        out.append(row)
    return out


def _link(number: str) -> str:
    from .api_billing import link
    return link("voucher", number)


class Decision(BaseModel):
    note: str = Field("", max_length=300)
    force: bool = False  # a payment from the app: approve although something needs a second look


def _get(s: Session, approval_id: int) -> m.Approval:
    a = s.scalar(select(m.Approval).where(m.Approval.id == approval_id).with_for_update())
    if a is None:
        raise HTTPException(404, "Not found")
    return a


@router.post("/approvals/{approval_id}/{action}")
def decide(approval_id: int, action: Literal["approve", "refuse"], body: Decision, request: Request, tasks: BackgroundTasks, user: m.User = Depends(current_user), s: Session = Depends(get_db)):
    a = _get(s, approval_id)
    if a.status != "pending":
        raise HTTPException(409, "This was already " + a.status)
    if user.username == a.asked_by:
        raise HTTPException(403, "You entered this yourself. Another person must approve it.")
    if user.must_change_password or not may_decide(user, a):
        raise HTTPException(403, "This is not for you to approve")
    if action == "refuse" and len(body.note.strip()) < 3:
        raise HTTPException(422, "Write why it is refused")
    a.status, a.decided_by, a.decided_on, a.note = "approved" if action == "approve" else "refused", user.username, today(), body.note.strip() or None
    member = payment = given = None
    if a.kind == "payment":
        from .api_online_pay import accept, clean
        if action == "approve":
            payment = accept(s, a, user, body.force)
        audit(s, user.username, "payment_claim", a.ref_id, a.status, after={"receipt": payment.receipt_no if payment else None, "note": a.note})
        clean(s)
    elif a.kind == "request":
        from .api_my_details import decide as answer
        given = answer(s, a, user, action == "approve")
    elif a.kind == "voucher":
        v = s.get(m.Voucher, a.ref_id)
        if v is None or v.cancelled:
            raise HTTPException(409, "This voucher was cancelled")
        audit(s, user.username, "voucher", v.id, a.status, after={"number": v.number, "note": a.note})
    else:
        member = s.get(m.Member, a.ref_id)
        if member is None or member.status not in ("pending", "refused"):
            raise HTTPException(409, "This member is not waiting any more")
        if action == "approve":
            set_member_status(s, member, "active", "New membership approved", user.username, today())
            join(s, member, a.data or {}, a.asked_by)
        else:
            set_member_status(s, member, "refused", a.note, user.username, today())
    s.commit()
    if member is not None and action == "approve":
        from .api_messages import after_join
        after_join(s, member, request, tasks, user.username)
    if payment is not None:
        from .api_messages import after_payment
        number = payment.receipt_no
        after_payment(s, payment, request, tasks, user.username)
        return {"status": a.status, "receipt_no": number}
    return {"status": a.status, "number": given}


def join(s: Session, member: m.Member, data: dict, who: str):
    """What makes a member a member: the Membership subscription and the invoice for the joining fee."""
    from .api_billing import Line, give_number, make_lines
    add_subscription(s, member, "membership", member.date_joined or today(), who)
    if data.get("fee"):
        b = m.Bill(invoice_type="Joining fee", member_id=member.id, due_date=today(), created_by=who,
                   **make_lines([Line(text="Joining fee", rate=Decimal(data["fee"]), vat_percent=data["vat"])]))
        s.add(b)
        give_number(s, b, today())


class Again(BaseModel):
    approver: str | None = Field(None, max_length=100)


@router.post("/members/{member_number}/ask-again")
def ask_again(member_number: str, body: Again, user: m.User = Depends(require("members.edit")), s: Session = Depends(get_db)):
    """A refused membership, after the details are corrected."""
    x = get_member(s, member_number)
    old = find(s, "member", x.id)
    if x.status != "refused":
        raise HTTPException(409, "Only a refused membership can be sent again")
    ask(s, "member", x.id, user, body.approver, old.data if old else None)
    set_member_status(s, x, "pending", "Sent again for approval", user.username, today())
    s.commit()
    return {"ok": True}
