"""Family (spouse and children under 18, with exceptions) and the family card page."""
import hashlib
import hmac
import secrets
from datetime import date
from typing import Literal

import segno
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import models as m
from .api_members import get_member, today
from .auth import require
from .deps import get_db
from .permissions import allowed
from .security import _secret
from .services import audit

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


class Person(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    relation: Literal["spouse", "child"]
    name: str = Field(min_length=2, max_length=200)
    date_of_birth: date | None = None
    exception_reason: str | None = Field(None, max_length=300)


@router.get("/members/{member_number}/family")
def family(member_number: str, user: m.User = Depends(require("members.view")), s: Session = Depends(get_db)):
    return [{"id": f.id, "relation": f.relation, "name": f.name, "date_of_birth": f.date_of_birth,
             "exception_reason": f.exception_reason, "ok": card_allowed(f)[0], "note": card_allowed(f)[1]}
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
                       exception_reason=reason, code=new_code("F"))
    s.add(f)
    s.flush()
    audit(s, user.username, "member", member.id, "family_add", after={"name": body.name, "exception": reason})
    s.commit()
    return {"id": f.id}


@router.post("/family/{family_id}/remove")
def remove(family_id: int, user: m.User = Depends(require("members.edit")), s: Session = Depends(get_db)):
    f = s.get(m.FamilyMember, family_id)
    if f is None:
        raise HTTPException(404, "Not found")
    f.active = False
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
