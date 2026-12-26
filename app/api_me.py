"""Member login by registered email (one-time code) and the member's own page."""
import hashlib
import hmac
import secrets
import time
from dataclasses import dataclass
from datetime import date

import segno

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from . import mailer, models as m
from .access_rules import MODES, everyone
from .api_billing import accrue_contracts, bills_for
from .api_events import form_link, form_of
from .api_family import card_allowed, new_code
from .api_members import Wishes, get_member, save_wishes, today, wishes_of
from .api_office import SETTINGS
from .api_offers import card_for
from .api_photos import data_url
from .api_screens import notices_now
from .api_receipts import token as receipt_token
from .auth import require
from .deps import get_db
from .groups import all_groups
from .numbers import number_of
from .security import _secret
from .messaging import note_sent, number, write
from .services import apply_expired_holds, audit, balance, outstanding, paid_up_to, unpaid_periods

router = APIRouter()
CODE_SECONDS, SESSION_SECONDS, MAX_TRIES = 600, 30 * 86400, 5


def _hash(text: str) -> str:
    return hmac.new(_secret().encode(), f"member:{text}".encode(), hashlib.sha256).hexdigest()


def send_mail(to: str, subject: str, text: str):
    mailer.send(to, subject, text)


@dataclass
class Person:
    """Who uses the app: a main member, or a spouse or child of the member."""
    member: m.Member
    family: m.FamilyMember | None = None

    @property
    def name(self) -> str:
        return (self.family or self.member).name

    @property
    def email(self) -> str | None:
        return (self.family or self.member).email

    def login(self, s: Session):
        return s.get(m.FamilyLogin, self.family.id) if self.family else s.get(m.MemberLogin, self.member.id)


def _by_email(s: Session, email: str) -> Person | None:
    """The main member comes first. An email that several people use belongs to nobody, unless one of them is a main member."""
    email = email.strip().lower()
    found = s.scalars(select(m.Member).where(func.lower(m.Member.email) == email, m.Member.status == "active")).all()
    if found:
        return Person(found[0]) if len(found) == 1 else None
    family = s.execute(select(m.Member, m.FamilyMember).join(m.FamilyMember, m.FamilyMember.member_id == m.Member.id)
                       .where(func.lower(func.trim(m.FamilyMember.email)) == email, m.FamilyMember.active, m.Member.status == "active")).all()
    return Person(*family[0]) if len(family) == 1 and card_allowed(s, family[0][1])[0] else None


def _new_code(s: Session, who: Person) -> str:
    code, now = f"{secrets.randbelow(10 ** 6):06d}", int(time.time())
    row = {"code_hash": _hash(code), "expires": now + CODE_SECONDS, "sent_at": now, "tries": 0}
    s.merge(m.FamilyLogin(family_id=who.family.id, **row) if who.family else m.MemberLogin(member_id=who.member.id, **row))
    return code


class Email(BaseModel):
    email: str = Field(max_length=200)


class Login(Email):
    code: str = Field(max_length=10)


@router.post("/member-app/request")
def request_code(body: Email, tasks: BackgroundTasks, s: Session = Depends(get_db)):
    if apply_expired_holds(s, today()):
        s.commit()
    who = _by_email(s, body.email)
    if not number(s, "msg_code_on") or not number(s, "msg_email_on"):
        return {"message": "Please ask the BKS office for a login code."}
    if who:
        row = who.login(s)
        if row is None or time.time() - row.sent_at >= 60:
            tasks.add_task(send_mail, who.email.strip(), *write(s, "code", {"code": _new_code(s, who), "name": who.name}))
            note_sent(s, "code", who.email.strip(), "member-app", who.member.id, today())
            s.commit()
    return {"message": "If this email is registered, a code has been sent."}  # same answer either way


@router.post("/member-app/verify")
def verify(body: Login, s: Session = Depends(get_db)):
    who = _by_email(s, body.email)
    row = who and who.login(s)
    if not row or row.expires < time.time() or row.tries >= MAX_TRIES:
        raise HTTPException(401, "Wrong or expired code")
    if not hmac.compare_digest(row.code_hash, _hash(body.code.strip())):
        row.tries += 1
        s.commit()
        raise HTTPException(401, "Wrong or expired code")
    row.expires = 0  # used once
    s.commit()
    body_ = f"{f'F{who.family.id}' if who.family else who.member.id}.{int(time.time()) + SESSION_SECONDS}"
    return {"token": f"{body_}.{_hash(body_)}"}


@router.post("/members/{member_number}/login-code")
def office_code(member_number: str, user: m.User = Depends(require("members.edit")), s: Session = Depends(get_db)):
    """The office can read a code to a member who is at the desk or has no email access."""
    member = get_member(s, member_number)
    if member.status != "active" or not member.email or _by_email(s, member.email) is None:
        raise HTTPException(409, "Needs an active member with an email that no other active member uses")
    code = _new_code(s, Person(member))
    audit(s, user.username, "member", member.id, "login_code")
    s.commit()
    return {"code": code, "email": member.email}


@router.post("/family/{family_id}/login-code")
def family_code(family_id: int, user: m.User = Depends(require("members.edit")), s: Session = Depends(get_db)):
    """The same for a spouse or child."""
    f = s.get(m.FamilyMember, family_id)
    if f is None or not f.active:
        raise HTTPException(404, "No such family member")
    member = s.get(m.Member, f.member_id)
    if member.status != "active":
        raise HTTPException(409, "The main member is not active, so nobody in the family can sign in")
    ok, note = card_allowed(s, f)
    if not ok:
        raise HTTPException(409, f"This person cannot sign in: {note}")
    if not (f.email or "").strip():
        raise HTTPException(409, "Add the email of this person first, and save the details")
    who = _by_email(s, f.email)
    if who is None or who.family is None or who.family.id != f.id:
        raise HTTPException(409, "Another person uses this email too. Each person needs an own email to sign in")
    code = _new_code(s, who)
    audit(s, user.username, "member", member.id, "login_code", after={"family": f.name})
    s.commit()
    return {"code": code, "email": f.email}


def signed_in(authorization: str = Header(""), s: Session = Depends(get_db)) -> Person:
    try:
        who, expires, sig = authorization.removeprefix("Bearer ").split(".")
        ok = hmac.compare_digest(sig, _hash(f"{who}.{expires}")) and int(expires) > time.time()
    except ValueError:
        ok = False
    f = s.get(m.FamilyMember, int(who[1:])) if ok and who.startswith("F") else None
    member = s.get(m.Member, f.member_id if f else int(who)) if ok and (f or who.isdigit()) else None
    if member is None or member.status != "active" or f and (not f.active or not card_allowed(s, f)[0]):
        raise HTTPException(401, "Please sign in again")
    return Person(member, f)


def main_only(who: Person = Depends(signed_in)) -> m.Member:
    """Money and the choices of the main member are not for the family."""
    if who.family:
        raise HTTPException(403, "Only the main member can see this")
    return who.member


def _events(s: Session) -> list[dict]:
    pictures = set(s.scalars(select(m.Picture.owner_id).where(m.Picture.kind == "event")))
    return [{"id": e.id, "name": e.name, "day": e.day, "end_day": e.end_day, "entry": MODES.get(e.entry, "Open to everyone"), "register": form_link(e) if e.needs_pass and form_of(e).open else None, "venue": e.venue, "starts": e.starts, "ends": e.ends, "note": e.note,
             "brochure": f"/public/pictures/event/{e.id}" if e.id in pictures else None, "calendar": f"/public/events/{e.id}/calendar.ics"}
            for e in s.scalars(select(m.Event).where(m.Event.public, m.Event.cancelled.is_(False), m.Event.end_day >= today()).order_by(m.Event.day, m.Event.starts).limit(20))]


def _wifi(s: Session) -> bool:
    """Show the menu item Wi-Fi Access only when the office has started it."""
    from .wifi.service import started  # the Wi-Fi module uses this file
    return started(s)


def _pay(s: Session, member: m.Member) -> dict:
    """The BenefitPay button on the dues page, and the payments the member sent."""
    from .api_online_pay import claims_of, is_on  # it uses this file
    return {"pay": is_on(s), "claims": claims_of(s, member)}


def _family_home(s: Session, who: Person) -> dict:
    """What a spouse or child sees: the own details and subscriptions. No dues, receipts or other family members."""
    f, member = who.family, who.member
    outstanding(s, member, today())
    subs = [{"name": x.type.name, "paid_up_to": paid_up_to(x)} for x in member.subscriptions if x.family_id == f.id and x.ended_on is None]
    s.commit()
    return {"family": True, "relation": f.relation, "name": f.name, "member_number": number_of(member.member_number, f.digit) or member.member_number, "main_member": member.name, "main_number": member.member_number, "wifi": _wifi(s),
            "photo": data_url(s, member.id, f"f{f.id}"), "subscriptions": subs, "notices": notices_now(s), "events": _events(s), "as_of": today()}


@router.get("/member-app/me")
def me(who: Person = Depends(signed_in), s: Session = Depends(get_db)):
    if who.family:
        return _family_home(s, who)
    member = who.member
    dues = outstanding(s, member, today())
    subs = [{"name": x.label, "paid_up_to": paid_up_to(x), "due": str(dues["by_subscription"][x.key]),
             "months": [{"start": p.start_date, "end": p.end_date, "balance": str(balance(p)), "charges": [{"name": c.charge_name, "amount": str(c.amount)} for c in p.lines if not c.waived],
                         "vat": str(p.vat)} for p in unpaid_periods(x) if p.start_date <= today()]} for x in member.subscriptions]
    row = s.get(m.Setting, "app_receipts_from")
    since = date.fromisoformat(row.value if row else SETTINGS["app_receipts_from"][1])
    receipts = [{"no": p.receipt_no, "date": p.paid_on, "amount": f"{p.amount:.3f}", "about": p.about,
                 "url": f"/static/receipt.html#no={p.receipt_no}&t={receipt_token(p.receipt_no)}"}
                for p in s.scalars(select(m.Payment).where(m.Payment.member_id == member.id, m.Payment.paid_on >= since).order_by(m.Payment.id.desc()).limit(200))]
    s.commit()
    accrue_contracts(s, today())
    s.commit()
    bills = [{"number": b["number"], "text": b["text"], "due_date": b["due_date"], "balance": b["balance"], "url": b["link"]}
             for b in bills_for(s, m.Bill.member_id == member.id, m.Bill.cancelled.is_(False)) if float(b["balance"]) > 0]
    people = [{"id": None, "name": member.name, "number": member.member_number}] + [{"id": f.id, "name": f.name, "number": number_of(member.member_number, f.digit), "email": bool((f.email or "").strip())}
                                                                                    for f in _own_family(s, member.id)]
    books = [{"name": b.name, "due": loan.due_on, "late": loan.due_on < today()} for b, loan in s.execute(
        select(m.Book, m.Loan).join(m.Loan, m.Loan.book_id == m.Book.id).where(m.Loan.member_id == member.id, m.Loan.returned_on.is_(None)).order_by(m.Loan.due_on))]
    problems = [{"day": p.day, "text": p.text, "answer": p.answer} for p in s.scalars(select(m.Problem).where(m.Problem.member_id == member.id).order_by(m.Problem.id.desc()).limit(5))]
    return {"family": False, "wifi": _wifi(s), **_pay(s, member), "name": member.name, "member_number": member.member_number, "total_due": str(dues["total"]), "books": books, "notices": notices_now(s), "problems": problems,
            "as_of": today(), "wishes": wishes_of(member), "receipts_from": since, "photo": data_url(s, member.id, "member"),
            "subscriptions": subs, "receipts": receipts, "bills": bills, "events": _events(s), "people": people}


def _own_family(s: Session, member_id: int) -> list[m.FamilyMember]:
    """The spouse, then the children, in the order of their numbers."""
    rows = s.scalars(select(m.FamilyMember).where(m.FamilyMember.member_id == member_id, m.FamilyMember.active)).all()
    return sorted(rows, key=lambda f: (f.relation != "spouse", f.digit or 99, f.date_of_birth or date.max, f.id))


@router.get("/member-app/cards")
def membership_cards(who: Person = Depends(signed_in), s: Session = Depends(get_db)):
    """The membership cards. The main member sees the whole family, a spouse or child only the own card."""
    member = who.member
    if who.family is None and s.get(m.MemberCard, member.id) is None:
        s.add(m.MemberCard(member_id=member.id, code=new_code("M")))
        audit(s, "member-app", "member", member.id, "card_issued")
        s.commit()
    rows = {x["family_id"]: x for x in everyone(s, today(), member.id)}
    names, out = {g.id: g.name for g in all_groups(s)}, []
    for f in [who.family] if who.family else [None, *_own_family(s, member.id)]:
        x = rows.get(f.id if f else None)
        if x is None or not x["code"]:
            continue
        v = x["verdict"]
        out.append({"id": f.id if f else None, "name": x["name"], "relation": x["relation"], "number": x["number"] or member.member_number, "category": None if f else next((names[g] for g in x["groups"] if g in names), None),
                    "since": member.date_joined.year if f is None and member.date_joined else None, "blood": (f or member).blood_group, "ok": v.allowed, "note": None if v.allowed else v.reason, "until": v.until if v.allowed else None,
                    "photo": data_url(s, member.id, f"f{f.id}" if f else "member"), "qr": segno.make_qr(x["code"], error="m").svg_data_uri(scale=8, border=2)})
    return out


@router.get("/member-app/card")
def privilege_card(family_id: int | None = None, who: Person = Depends(signed_in), s: Session = Depends(get_db)):
    """The privilege card: a new number and QR each time it is asked for, about once a minute."""
    member = who.member
    if who.family and family_id not in (None, who.family.id):
        raise HTTPException(404, "Not found")
    family = who.family or (s.get(m.FamilyMember, family_id) if family_id else None)
    if family_id and (family is None or family.member_id != member.id):
        raise HTTPException(404, "Not found")
    return card_for(s, member, family)


@router.post("/member-app/wishes")
def my_wishes(body: Wishes, member: m.Member = Depends(main_only), s: Session = Depends(get_db)):
    """The member chooses the day to celebrate, or no wishes at all."""
    save_wishes(s, member, body, "member-app")
    return {"ok": True}


@router.get("/member-app/books")
def books(q: str = "", free: bool = False, skip: int = 0, who: Person = Depends(signed_in), s: Session = Depends(get_db)):
    """The library books, only to look. Never who has a book, or until when."""
    out = select(m.Loan.id).where(m.Loan.book_id == m.Book.id, m.Loan.returned_on.is_(None)).exists()
    query = select(m.Book.name, m.Book.author, m.Book.book_no, m.Book.category, or_(m.Book.issued, out).label("out"))
    for word in q.lower().split()[:6]:
        like = "%" + word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        query = query.where(or_(*(func.lower(x).like(like, escape="\\") for x in (m.Book.name, m.Book.author, m.Book.book_no))))
    if free:
        query = query.where(m.Book.issued.is_(False), ~out)
    total = s.scalar(select(func.count()).select_from(query.subquery()))
    rows = s.execute(query.order_by(func.lower(m.Book.name), m.Book.id).offset(max(0, skip)).limit(30))
    return {"total": total, "books": [{"name": b.name, "author": b.author, "number": b.book_no, "category": b.category, "available": not b.out} for b in rows]}


class Report(BaseModel):
    text: str = Field(min_length=5, max_length=1000)


@router.post("/member-app/problem", status_code=201)
def report(body: Report, who: Person = Depends(signed_in), s: Session = Depends(get_db)):
    """A question or a mistake, with the dues the member was looking at."""
    member = who.member
    if s.scalar(select(func.count()).select_from(m.Problem).where(m.Problem.member_id == member.id, m.Problem.answer.is_(None))) >= 3:
        raise HTTPException(409, "You already have three open questions. The office will answer them first.")
    dues = outstanding(s, member, today())
    s.add(m.Problem(member_id=member.id, day=today(), text=(f"From {who.name} ({who.family.relation}): " if who.family else "") + body.text.strip(), shown={"total": str(dues["total"]), **{k: str(v) for k, v in dues["by_subscription"].items()}}))
    s.commit()
    return {"ok": True}
