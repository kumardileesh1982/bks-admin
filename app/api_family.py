"""Family (spouse and children under 18, with exceptions) and the family card page."""
import hashlib
import hmac
import secrets
from datetime import date
from decimal import Decimal
from typing import Literal

import segno
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import models as m
from .api_members import get_member, today
from .api_photos import data_url
from .auth import require
from .deps import get_db
from .permissions import allowed
from .security import _secret
from .services import audit, outstanding, paid_up_to

router = APIRouter()


def new_code(prefix: str) -> str:
    """The number inside a card QR: digits only and 18 long, so a Hikvision reader can hold it as a card number.
    The first digit tells the kind of card; the rest is random and cannot be guessed."""
    return {"M": "1", "F": "2", "E": "3"}[prefix] + f"{secrets.randbelow(10 ** 17):017d}"


def adult(dob: date, on: date) -> bool:
    return (on.year - dob.year) - ((on.month, on.day) < (dob.month, dob.day)) >= 18


def card_allowed(f: m.FamilyMember) -> tuple[bool, str]:
    if not f.active:
        return False, "Card cancelled"
    if f.relation == "child" and not f.exception_reason and adult(f.date_of_birth, today()):
        return False, "Child is 18 or over"
    return True, "OK"


def _family(s: Session, member_id: int):
    return s.scalars(select(m.FamilyMember).where(m.FamilyMember.member_id == member_id, m.FamilyMember.active)
                     .order_by(m.FamilyMember.relation.desc(), m.FamilyMember.id)).all()


PROFILE = ["cpr", "mobile", "whatsapp", "email", "blood_group", "education", "profession", "designation", "company_name"]


class Profile(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    cpr: str | None = Field(None, max_length=20)
    mobile: str | None = Field(None, max_length=20)
    whatsapp: str | None = Field(None, max_length=20)
    email: str | None = Field(None, max_length=200)
    blood_group: str | None = Field(None, max_length=5)
    education: str | None = Field(None, max_length=50)
    profession: str | None = Field(None, max_length=100)
    designation: str | None = Field(None, max_length=100)
    company_name: str | None = Field(None, max_length=200)


class Person(Profile):
    relation: Literal["spouse", "child"]
    name: str = Field(min_length=2, max_length=200)
    date_of_birth: date | None = None
    exception_reason: str | None = Field(None, max_length=300)


@router.get("/members/{member_number}/family")
def family(member_number: str, user: m.User = Depends(require("members.view")), s: Session = Depends(get_db)):
    return [{"id": f.id, "relation": f.relation, "name": f.name, "date_of_birth": f.date_of_birth,
             "exception_reason": f.exception_reason, "mobile": f.mobile, "blood_group": f.blood_group, "education": f.education, "ok": card_allowed(f)[0], "note": card_allowed(f)[1]}
            for f in _family(s, get_member(s, member_number).id)]


@router.post("/members/{member_number}/family", status_code=201)
def add(member_number: str, body: Person, user: m.User = Depends(require("members.edit")), s: Session = Depends(get_db)):
    member = get_member(s, member_number)
    reason = body.exception_reason or None
    if body.relation == "spouse":
        reason = None
        if any(f.relation == "spouse" for f in _family(s, member.id)):
            raise HTTPException(409, "A spouse is already added")
    else:
        if body.date_of_birth is None or body.date_of_birth > today():
            raise HTTPException(422, "A child needs a correct date of birth")
        if not adult(body.date_of_birth, today()):
            reason = None
        elif not reason:
            raise HTTPException(422, "This child is 18 or over. Enter the exception reason to add.")
        elif not allowed(user.role, "access.manage"):
            raise HTTPException(403, "Only the Office Secretary or admin can give an age exception")
    f = m.FamilyMember(member_id=member.id, relation=body.relation, name=body.name, date_of_birth=body.date_of_birth,
                       exception_reason=reason, code=new_code("F"), **{k: getattr(body, k) or None for k in PROFILE})
    s.add(f)
    s.flush()
    audit(s, user.username, "member", member.id, "family_add", after={"name": body.name, "exception": reason})
    s.commit()
    return {"id": f.id}


def _one(s: Session, family_id: int) -> m.FamilyMember:
    f = s.get(m.FamilyMember, family_id)
    if f is None or not f.active:
        raise HTTPException(404, "No such family member")
    return f


@router.get("/family/{family_id}")
def profile(family_id: int, user: m.User = Depends(require("members.view")), s: Session = Depends(get_db)):
    """The profile of a spouse or child: an associate member, with their own subscriptions but no membership."""
    f = _one(s, family_id)
    member, day = s.get(m.Member, f.member_id), today()
    dues = outstanding(s, member, day)
    subs = [{"code": x.key, "name": x.type.name, "paid_up_to": paid_up_to(x), "due_now": str(dues["by_subscription"][x.key]), "ended_on": x.ended_on} for x in member.subscriptions if x.family_id == f.id]
    taken = {x.type.code for x in member.subscriptions if x.family_id == f.id and x.ended_on is None}
    types = [{"code": t.code, "name": t.name} for t in s.scalars(select(m.SubscriptionType).order_by(m.SubscriptionType.id))
             if t.code != "membership" and t.for_family and t.code not in taken]
    s.commit()  # periods that have started are saved
    ok, note = card_allowed(f)
    out = {k: getattr(f, k) for k in ("id", "relation", "name", "date_of_birth", "exception_reason", *PROFILE)}
    if out["cpr"] and not allowed(user.role, "members.edit"):
        out["cpr"] = "•••" + out["cpr"][-3:]
    return {**out, "card_ok": ok, "card_note": note, "member_number": member.member_number, "member_name": member.name, "status": member.status, "photo": data_url(s, member.id, f"f{f.id}"),
            "subscriptions": subs, "can_take": types, "total_due": f"{sum((Decimal(x['due_now']) for x in subs), Decimal(0)):.3f}"}


class ProfileEdit(Profile):
    name: str = Field(min_length=2, max_length=200)
    date_of_birth: date | None = None


@router.put("/family/{family_id}")
def edit(family_id: int, body: ProfileEdit, user: m.User = Depends(require("members.edit")), s: Session = Depends(get_db)):
    f = _one(s, family_id)
    if f.relation == "child" and (body.date_of_birth is None or body.date_of_birth > today()):
        raise HTTPException(422, "A child needs a correct date of birth")
    if f.relation == "child" and adult(body.date_of_birth, today()) and not f.exception_reason:
        raise HTTPException(422, "This child is 18 or over. Remove the child, and add again with the exception reason.")
    before, after = {}, {}
    for k, v in body.model_dump().items():
        v = v or None
        if getattr(f, k) != v:
            before[k], after[k] = (str(x) if x is not None else None for x in (getattr(f, k), v))
            setattr(f, k, v)
    if "name" in after:
        for x in s.scalars(select(m.MemberSubscription).where(m.MemberSubscription.family_id == f.id)):
            x.person = f.name  # the name printed on receipts
    if after:
        audit(s, user.username, "member", f.member_id, "family_edit", before=before, after={"family": f.id, **after})
    s.commit()
    return {"changed": sorted(after)}


@router.post("/family/{family_id}/remove")
def remove(family_id: int, user: m.User = Depends(require("members.edit")), s: Session = Depends(get_db)):
    f = s.get(m.FamilyMember, family_id)
    if f is None:
        raise HTTPException(404, "Not found")
    f.active = False
    for x in s.scalars(select(m.MemberSubscription).where(m.MemberSubscription.family_id == f.id, m.MemberSubscription.ended_on.is_(None))):
        x.ended_on = today()  # no new months for someone who is no longer in the family list
    audit(s, user.username, "member", f.member_id, "family_remove", after={"name": f.name})
    s.commit()
    return {"ok": True}


def _sign(code: str) -> str:
    return hmac.new(_secret().encode(), f"cards:{code}".encode(), hashlib.sha256).hexdigest()[:32]


@router.get("/members/{member_number}/cards-link")
def cards_link(member_number: str, user: m.User = Depends(require("members.edit")), s: Session = Depends(get_db)):
    member = get_member(s, member_number)
    row = s.get(m.MemberCard, member.id)
    if row is None:
        row = m.MemberCard(member_id=member.id, code=new_code("M"))
        s.add(row)
        audit(s, user.username, "member", member.id, "card_issued")
        s.commit()
    return {"url": f"/static/cards.html#c={row.code}&t={_sign(row.code)}"}


@router.get("/public/cards")
def cards(c: str, t: str, s: Session = Depends(get_db)):
    row = s.scalar(select(m.MemberCard).where(m.MemberCard.code == c))
    if row is None or not hmac.compare_digest(t, _sign(c)):
        raise HTTPException(404, "Cards not found")
    member = s.get(m.Member, row.member_id)

    def one(name, relation, code):
        return {"name": name, "relation": relation, "member_number": member.member_number,
                "qr": segno.make(code).svg_data_uri(scale=8)}

    return [one(member.name, "Member", row.code)] + [
        one(f.name, f.relation.title(), f.code) for f in _family(s, member.id) if card_allowed(f)[0]]
