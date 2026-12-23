"""Full member details: view, edit and add."""
from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import models as m
from .access_rules import plates_of
from .api_members import get_member, today
from .auth import require
from .deps import get_db
from .permissions import allowed
from .services import add_subscription, audit

router = APIRouter()

COLUMNS = ["title", "name", "cpr", "old_member_number", "date_joined", "date_of_birth", "blood_group", "education",
           "mobile", "whatsapp", "phone", "email", "address_bahrain", "address_india", "kerala_district",
           "profession", "designation", "company_name", "proposed_by", "seconded_by"]
EXTRA = ["interests", "other_clubs", "emergency_bahrain", "emergency_india", "spouse", "children",
         "associate_member", "vehicles"]
REQUIRED = {"name": "Name", "cpr": "CPR", "email": "Email", "mobile": "Mobile", "whatsapp": "WhatsApp"}


class Details(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    member_number: str | None = None
    title: str | None = None
    name: str | None = None
    cpr: str | None = None
    old_member_number: str | None = None
    date_joined: date | None = None
    date_of_birth: date | None = None
    blood_group: str | None = None
    education: str | None = None
    mobile: str | None = None
    whatsapp: str | None = None
    phone: str | None = None
    email: str | None = None
    address_bahrain: str | None = None
    address_india: str | None = None
    kerala_district: str | None = None
    profession: str | None = None
    designation: str | None = None
    company_name: str | None = None
    proposed_by: str | None = None
    seconded_by: str | None = None
    interests: str | None = None
    other_clubs: str | None = None
    emergency_bahrain: str | None = None
    emergency_india: str | None = None
    spouse: str | None = None
    children: str | None = None
    associate_member: str | None = None
    vehicles: str | None = None


def _check_lengths(values: dict):
    for k, v in values.items():
        col = m.Member.__table__.columns.get(k)
        limit = getattr(col.type, "length", None) if col is not None else 1000
        if isinstance(v, str) and limit and len(v) > limit:
            raise HTTPException(422, f"{k.replace('_', ' ')} is too long (limit {limit})")


def _check_cpr(s: Session, cpr: str | None, own_id: int | None = None):
    other = cpr and s.scalar(select(m.Member).where(m.Member.cpr == cpr, m.Member.id != (own_id or 0)))
    if other:
        raise HTTPException(409, f"This CPR already belongs to member {other.member_number}")


def _check_vehicles(s: Session, text: str):
    row = s.get(m.Setting, "vehicle_limit")
    limit = int(row.value) if row else 3
    if len(plates_of({"vehicles": text})) > limit:
        raise HTTPException(422, f"The limit is {limit} vehicles for each member")


@router.get("/members/{member_number}/details")
def details(member_number: str, user: m.User = Depends(require("members.view")), s: Session = Depends(get_db)):
    member = get_member(s, member_number)
    out = {k: getattr(member, k) for k in COLUMNS}
    out.update({k: (member.extra or {}).get(k) for k in EXTRA})
    if not allowed(user.role, "members.edit") and out["cpr"]:
        out["cpr"] = "•••" + out["cpr"][-3:]
    return out


@router.put("/members/{member_number}/details")
def save(member_number: str, body: Details, user: m.User = Depends(require("members.edit")), s: Session = Depends(get_db)):
    member = get_member(s, member_number)
    values = {k: (None if v == "" else v) for k, v in body.model_dump(exclude_unset=True).items() if k != "member_number"}
    if "name" in values and not values["name"]:
        raise HTTPException(422, "Name cannot be empty")
    _check_lengths(values)
    if values.get("cpr") and values["cpr"] != member.cpr:
        _check_cpr(s, values["cpr"], member.id)
    if values.get("vehicles") and values["vehicles"] != (member.extra or {}).get("vehicles"):
        _check_vehicles(s, values["vehicles"])
    before, after, extra = {}, {}, dict(member.extra or {})
    for k, v in values.items():
        old = extra.get(k) if k in EXTRA else getattr(member, k)
        if old == v:
            continue
        before[k], after[k] = (str(x) if x is not None else None for x in (old, v))
        if k in EXTRA:
            extra[k] = v
        else:
            setattr(member, k, v)
    member.extra = extra
    if after:
        audit(s, user.username, "member", member.id, "edit", before=before, after=after)
    s.commit()
    return {"changed": sorted(after)}


@router.post("/members", status_code=201)
def add(body: Details, user: m.User = Depends(require("members.edit")), s: Session = Depends(get_db)):
    values = {k: v for k, v in body.model_dump().items() if v not in (None, "")}
    missing = [label for k, label in REQUIRED.items() if k not in values]
    if missing:
        raise HTTPException(422, "Please fill in: " + ", ".join(missing))
    number = values.pop("member_number", None)
    if not number:
        used = [int(n) for n in s.scalars(select(m.Member.member_number)) if n.isdigit()]
        number = str(max(used, default=10000) + 1)
    if len(number) > 20 or s.scalar(select(m.Member).where(m.Member.member_number == number)):
        raise HTTPException(409, "This member number is already used or is too long")
    _check_lengths(values)
    _check_cpr(s, values["cpr"])
    if values.get("vehicles"):
        _check_vehicles(s, values["vehicles"])
    values.setdefault("date_joined", today())
    member = m.Member(member_number=number, extra={k: values.pop(k) for k in EXTRA if k in values}, **values)
    s.add(member)
    s.flush()
    add_subscription(s, member, "membership", member.date_joined, user.username)
    audit(s, user.username, "member", member.id, "add", after={"member_number": number})
    s.commit()
    return {"member_number": number}
