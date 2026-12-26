"""Family (spouse, and children up to the age limit) and the family card page."""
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
from .access_rules import CHILD_AGE, birthday
from .api_members import get_member, today
from .api_photos import data_url
from .auth import require
from .deps import get_db
from .numbers import allocate, number_of, problem
from .permissions import allowed
from .security import _secret
from .services import audit, outstanding, paid_up_to

router = APIRouter()


def new_code(prefix: str) -> str:
    """The number inside a card QR: digits only and 18 long, so a Hikvision reader can hold it as a card number.
    The first digit tells the kind of card; the rest is random and cannot be guessed."""
    return {"M": "1", "F": "2", "E": "3", "S": "4"}[prefix] + f"{secrets.randbelow(10 ** 17):017d}"


def child_age(s: Session) -> int:
    row = s.get(m.Setting, "child_age")
    return int(row.value) if row else CHILD_AGE


def too_old(dob: date, on: date, limit: int) -> bool:
    return on >= birthday(dob, limit + 1)


def card_allowed(s: Session, f: m.FamilyMember) -> tuple[bool, str]:
    if not f.active:
        return False, "Card cancelled"
    if f.relation == "child" and not f.exception_reason:
        if f.date_of_birth is None:
            return False, "Date of birth is missing"
        if too_old(f.date_of_birth, today(), child_age(s)):
            return False, f"Child is over {child_age(s)}"
    return True, "OK"


def _family(s: Session, member_id: int):
    return s.scalars(select(m.FamilyMember).where(m.FamilyMember.member_id == member_id, m.FamilyMember.active)
                     .order_by(m.FamilyMember.relation.desc(), m.FamilyMember.id)).all()


CPR_FIXED = "The CPR number cannot be changed. If it was typed wrong, only the full admin can correct it."
PROFILE = ["cpr", "mobile", "whatsapp", "email", "blood_group", "education", "profession", "designation", "company_name", "in_bahrain", "working", "interests", "school"]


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
    in_bahrain: bool | None = None
    working: bool | None = None
    interests: str | None = Field(None, max_length=500)
    school: str | None = Field(None, max_length=200)


def answers(relation: str, body: Profile) -> dict:
    """The questions for a spouse and for a child. What does not apply is left empty."""
    v = {k: (x if isinstance(x, bool) else x or None) for k, x in ((k, getattr(body, k)) for k in PROFILE)}
    need = []
    if v["in_bahrain"] is None:
        need.append("In Bahrain, yes or no")
    elif v["in_bahrain"]:
        need += [] if v["cpr"] else ["CPR number"]
    else:
        v["cpr"] = None
    if relation == "spouse":
        v["school"] = None
        need += [] if v["interests"] else ["Areas of interest"]
        if v["working"] is None:
            need.append("Working, yes or no")
        elif v["working"]:
            need += [] if v["company_name"] else ["Company"]
        else:
            v.update(company_name=None, profession=None, designation=None)
    else:
        v.update(working=None, company_name=None, profession=None, designation=None)
        need += [] if v["school"] else ["School"]
    if need:
        raise HTTPException(422, "Please fill in: " + ", ".join(need))
    return v


class Person(Profile):
    relation: Literal["spouse", "child"]
    name: str = Field(min_length=2, max_length=200)
    date_of_birth: date | None = None


@router.get("/members/{member_number}/family")
def family(member_number: str, user: m.User = Depends(require("members.view")), s: Session = Depends(get_db)):
    member = get_member(s, member_number)
    return [{"id": f.id, "number": number_of(member.member_number, f.digit), "relation": f.relation, "name": f.name, "date_of_birth": f.date_of_birth,
             "exception_reason": f.exception_reason, "mobile": f.mobile, "blood_group": f.blood_group, "education": f.education, "ok": card_allowed(s, f)[0], "note": card_allowed(s, f)[1]}
            for f in _family(s, member.id)]


@router.post("/members/{member_number}/family", status_code=201)
def add(member_number: str, body: Person, user: m.User = Depends(require("members.edit")), s: Session = Depends(get_db)):
    member = get_member(s, member_number)
    if body.relation == "spouse" and any(f.relation == "spouse" for f in _family(s, member.id)):
        raise HTTPException(409, "A spouse is already added")
    if body.relation == "child":
        _check_child(s, body.date_of_birth)
    f = add_person(s, member, body, user.username)
    s.commit()
    return {"id": f.id, "number": number_of(member.member_number, f.digit)}


def add_person(s: Session, member: m.Member, body: Person, who: str) -> m.FamilyMember:
    """A new spouse or child gets the card code and the membership number here."""
    f = m.FamilyMember(member_id=member.id, relation=body.relation, name=body.name, date_of_birth=body.date_of_birth, code=new_code("F"), **answers(body.relation, body))
    s.add(f)
    s.flush()
    allocate(s, member.id)
    audit(s, who, "member", member.id, "family_add", after={"name": body.name, "number": number_of(member.member_number, f.digit)})
    return f


def _check_child(s: Session, dob: date | None):
    if dob is None or dob > today():
        raise HTTPException(422, "A child needs a correct date of birth")
    if too_old(dob, today(), child_age(s)):
        raise HTTPException(422, f"A child can be added up to {child_age(s)} years of age")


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
    ok, note = card_allowed(s, f)
    out = {k: getattr(f, k) for k in ("id", "relation", "name", "date_of_birth", "exception_reason", *PROFILE)}
    if out["cpr"] and not allowed(user, "members.edit"):
        out["cpr"] = "•••" + out["cpr"][-3:]
    return {**out, "card_ok": ok, "card_note": note, "number": number_of(member.member_number, f.digit), "member_number": member.member_number, "member_name": member.name, "status": member.status, "photo": data_url(s, member.id, f"f{f.id}"),
            "subscriptions": subs, "can_take": types, "total_due": f"{sum((Decimal(x['due_now']) for x in subs), Decimal(0)):.3f}"}


class Number(BaseModel):
    number: str = Field(min_length=2, max_length=20)


@router.put("/family/{family_id}/number")
def set_number(family_id: int, body: Number, user: m.User = Depends(require("members.number")), s: Session = Depends(get_db)):
    """Correct the number by hand. When a brother or sister has it, the two are exchanged."""
    f = _one(s, family_id)
    main, new = s.get(m.Member, f.member_id).member_number, body.number.strip()
    if wrong := problem(main, f.relation, new):
        raise HTTPException(422, wrong[0].upper() + wrong[1:])
    if s.scalar(select(m.Member.id).where(m.Member.member_number == new)):
        raise HTTPException(409, "Another main member has this number")
    before, digit = f.digit, int(new[-1])
    other = next((x for x in _family(s, f.member_id) if x.digit == digit and x.id != f.id), None)
    f.digit = digit
    if other:
        other.digit = before
    audit(s, user.username, "member", f.member_id, "family_number", before={"name": f.name, "number": number_of(main, before)}, after={"number": new, "exchanged_with": other.name if other else None})
    s.commit()
    allocate(s, f.member_id)
    s.commit()
    return {"number": new, "exchanged_with": other.name if other else None}


class ProfileEdit(Profile):
    name: str = Field(min_length=2, max_length=200)
    date_of_birth: date | None = None


@router.put("/family/{family_id}")
def edit(family_id: int, body: ProfileEdit, user: m.User = Depends(require("members.edit")), s: Session = Depends(get_db)):
    f = _one(s, family_id)
    if f.relation == "child" and not f.exception_reason and body.date_of_birth != f.date_of_birth:
        _check_child(s, body.date_of_birth)
    before, after, told = {}, {}, answers(f.relation, body)
    if f.cpr and not allowed(user, "*"):  # a saved CPR stays, also for someone who left Bahrain
        if body.cpr and body.cpr != f.cpr:
            raise HTTPException(403, CPR_FIXED)
        told["cpr"] = f.cpr
    for k, v in {"name": body.name, "date_of_birth": body.date_of_birth, **told}.items():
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

    def one(name, relation, code, digit=None):
        return {"name": name, "relation": relation, "member_number": number_of(member.member_number, digit) or member.member_number,
                "qr": segno.make_qr(code).svg_data_uri(scale=8)}

    return [one(member.name, "Member", row.code)] + [
        one(f.name, f.relation.title(), f.code, f.digit) for f in _family(s, member.id) if card_allowed(s, f)[0]]
