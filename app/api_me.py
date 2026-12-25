"""Member login by registered email (one-time code) and the member's own page."""
import hashlib
import hmac
import secrets
import time
from datetime import date

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import mailer, models as m
from .access_rules import MODES
from .api_billing import accrue_contracts, bills_for
from .api_events import form_link, form_of
from .api_family import cards_link
from .api_members import Wishes, get_member, save_wishes, today, wishes_of
from .api_office import SETTINGS
from .api_offers import card_for
from .api_photos import data_url
from .api_screens import notices_now
from .api_receipts import token as receipt_token
from .auth import require
from .deps import get_db
from .security import _secret
from .messaging import note_sent, number, write
from .services import apply_expired_holds, audit, balance, outstanding, paid_up_to, unpaid_periods

router = APIRouter()
CODE_SECONDS, SESSION_SECONDS, MAX_TRIES = 600, 30 * 86400, 5


def _hash(text: str) -> str:
    return hmac.new(_secret().encode(), f"member:{text}".encode(), hashlib.sha256).hexdigest()


def send_mail(to: str, subject: str, text: str):
    mailer.send(to, subject, text)


def _by_email(s: Session, email: str) -> m.Member | None:
    found = s.scalars(select(m.Member).where(func.lower(m.Member.email) == email.strip().lower(),
                                             m.Member.status == "active")).all()
    return found[0] if len(found) == 1 else None


def _new_code(s: Session, member: m.Member) -> str:
    code, now = f"{secrets.randbelow(10 ** 6):06d}", int(time.time())
    s.merge(m.MemberLogin(member_id=member.id, code_hash=_hash(code), expires=now + CODE_SECONDS, sent_at=now, tries=0))
    return code


class Email(BaseModel):
    email: str = Field(max_length=200)


class Login(Email):
    code: str = Field(max_length=10)


@router.post("/member-app/request")
def request_code(body: Email, tasks: BackgroundTasks, s: Session = Depends(get_db)):
    if apply_expired_holds(s, today()):
        s.commit()
    member = _by_email(s, body.email)
    if not number(s, "msg_code_on") or not number(s, "msg_email_on"):
        return {"message": "Please ask the BKS office for a login code."}
    if member:
        row = s.get(m.MemberLogin, member.id)
        if row is None or time.time() - row.sent_at >= 60:
            tasks.add_task(send_mail, member.email, *write(s, "code", {"code": _new_code(s, member), "name": member.name}))
            note_sent(s, "code", member.email, "member-app", member.id, today())
            s.commit()
    return {"message": "If this email is registered, a code has been sent."}  # same answer either way


@router.post("/member-app/verify")
def verify(body: Login, s: Session = Depends(get_db)):
    member = _by_email(s, body.email)
    row = member and s.get(m.MemberLogin, member.id)
    if not row or row.expires < time.time() or row.tries >= MAX_TRIES:
        raise HTTPException(401, "Wrong or expired code")
    if not hmac.compare_digest(row.code_hash, _hash(body.code.strip())):
        row.tries += 1
        s.commit()
        raise HTTPException(401, "Wrong or expired code")
    row.expires = 0  # used once
    s.commit()
    body_ = f"{member.id}.{int(time.time()) + SESSION_SECONDS}"
    return {"token": f"{body_}.{_hash(body_)}"}


@router.post("/members/{member_number}/login-code")
def office_code(member_number: str, user: m.User = Depends(require("members.edit")), s: Session = Depends(get_db)):
    """The office can read a code to a member who is at the desk or has no email access."""
    member = get_member(s, member_number)
    if member.status != "active" or not member.email or _by_email(s, member.email) is None:
        raise HTTPException(409, "Needs an active member with an email that no other active member uses")
    code = _new_code(s, member)
    audit(s, user.username, "member", member.id, "login_code")
    s.commit()
    return {"code": code, "email": member.email}


def signed_in(authorization: str = Header(""), s: Session = Depends(get_db)) -> m.Member:
    try:
        member_id, expires, sig = authorization.removeprefix("Bearer ").split(".")
        ok = hmac.compare_digest(sig, _hash(f"{member_id}.{expires}")) and int(expires) > time.time()
    except ValueError:
        ok = False
    member = s.get(m.Member, int(member_id)) if ok else None
    if member is None or member.status != "active":
        raise HTTPException(401, "Please sign in again")
    return member


@router.get("/member-app/me")
def me(member: m.Member = Depends(signed_in), s: Session = Depends(get_db)):
    dues = outstanding(s, member, today())
    subs = [{"name": x.label, "paid_up_to": paid_up_to(x), "due": str(dues["by_subscription"][x.key]),
             "months": [{"start": p.start_date, "end": p.end_date, "balance": str(balance(p)), "charges": [{"name": c.charge_name, "amount": str(c.amount)} for c in p.lines if not c.waived],
                         "vat": str(p.vat)} for p in unpaid_periods(x) if p.start_date <= today()]} for x in member.subscriptions]
    row = s.get(m.Setting, "app_receipts_from")
    since = date.fromisoformat(row.value if row else SETTINGS["app_receipts_from"][1])
    receipts = [{"no": p.receipt_no, "date": p.paid_on, "amount": f"{p.amount:.3f}", "about": p.about,
                 "url": f"/static/receipt.html#no={p.receipt_no}&t={receipt_token(p.receipt_no)}"}
                for p in s.scalars(select(m.Payment).where(m.Payment.member_id == member.id, m.Payment.paid_on >= since).order_by(m.Payment.id.desc()).limit(200))]
    cards = cards_link(member.member_number, m.User(username="member-app"), s)["url"]
    s.commit()
    accrue_contracts(s, today())
    s.commit()
    bills = [{"number": b["number"], "text": b["text"], "due_date": b["due_date"], "balance": b["balance"], "url": b["link"]}
             for b in bills_for(s, m.Bill.member_id == member.id, m.Bill.cancelled.is_(False)) if float(b["balance"]) > 0]
    pictures = set(s.scalars(select(m.Picture.owner_id).where(m.Picture.kind == "event")))
    events = [{"id": e.id, "name": e.name, "day": e.day, "end_day": e.end_day, "entry": MODES.get(e.entry, "Open to everyone"), "register": form_link(e) if e.needs_pass and form_of(e).open else None, "venue": e.venue, "starts": e.starts, "ends": e.ends, "note": e.note,
               "brochure": f"/public/pictures/event/{e.id}" if e.id in pictures else None, "calendar": f"/public/events/{e.id}/calendar.ics"}
              for e in s.scalars(select(m.Event).where(m.Event.public, m.Event.cancelled.is_(False), m.Event.end_day >= today()).order_by(m.Event.day, m.Event.starts).limit(20))]
    people = [{"id": None, "name": member.name}] + [{"id": f.id, "name": f.name} for f in s.scalars(
        select(m.FamilyMember).where(m.FamilyMember.member_id == member.id, m.FamilyMember.active).order_by(m.FamilyMember.id))]
    books = [{"name": b.name, "due": loan.due_on, "late": loan.due_on < today()} for b, loan in s.execute(
        select(m.Book, m.Loan).join(m.Loan, m.Loan.book_id == m.Book.id).where(m.Loan.member_id == member.id, m.Loan.returned_on.is_(None)).order_by(m.Loan.due_on))]
    problems = [{"day": p.day, "text": p.text, "answer": p.answer} for p in s.scalars(select(m.Problem).where(m.Problem.member_id == member.id).order_by(m.Problem.id.desc()).limit(5))]
    return {"name": member.name, "member_number": member.member_number, "total_due": str(dues["total"]), "books": books, "notices": notices_now(s), "problems": problems,
            "as_of": today(), "wishes": wishes_of(member), "receipts_from": since, "photo": data_url(s, member.id, "member"),
            "subscriptions": subs, "receipts": receipts, "cards": cards, "bills": bills, "events": events, "people": people}


@router.get("/member-app/card")
def privilege_card(family_id: int | None = None, member: m.Member = Depends(signed_in), s: Session = Depends(get_db)):
    """The privilege card: a new number and QR each time it is asked for, about once a minute."""
    family = s.get(m.FamilyMember, family_id) if family_id else None
    if family_id and (family is None or family.member_id != member.id):
        raise HTTPException(404, "Not found")
    return card_for(s, member, family)


@router.post("/member-app/wishes")
def my_wishes(body: Wishes, member: m.Member = Depends(signed_in), s: Session = Depends(get_db)):
    """The member chooses the day to celebrate, or no wishes at all."""
    save_wishes(s, member, body, "member-app")
    return {"ok": True}


class Report(BaseModel):
    text: str = Field(min_length=5, max_length=1000)


@router.post("/member-app/problem", status_code=201)
def report(body: Report, member: m.Member = Depends(signed_in), s: Session = Depends(get_db)):
    """A question or a mistake, with the dues the member was looking at."""
    if s.scalar(select(func.count()).select_from(m.Problem).where(m.Problem.member_id == member.id, m.Problem.answer.is_(None))) >= 3:
        raise HTTPException(409, "You already have three open questions. The office will answer them first.")
    dues = outstanding(s, member, today())
    s.add(m.Problem(member_id=member.id, day=today(), text=body.text.strip(), shown={"total": str(dues["total"]), **{k: str(v) for k, v in dues["by_subscription"].items()}}))
    s.commit()
    return {"ok": True}
