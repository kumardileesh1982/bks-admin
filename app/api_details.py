"""Full member details: view, edit and add."""
import re
from datetime import date
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import models as m
from .access_rules import plates_of
from .api_lists import BASE, OPTIONAL, values as list_values
from .api_members import get_member, today
from .api_approvals import ask, join, needed as must_ask
from .api_family import CPR_FIXED
from .api_messages import after_join
from .groups import all_groups, put, vip_id
from .auth import require
from .deps import get_db
from .numbers import allocate, next_main
from .permissions import allowed
from .services import audit

router = APIRouter()
ENDS = "A main member's number ends with 0, such as 10250. The spouse then gets 1 and the children 2, 3 and so on"

COLUMNS = ["title", "name", "cpr", "old_member_number", "date_joined", "date_of_birth", "blood_group", "education",
           "mobile", "whatsapp", "phone", "email", "address_bahrain", "address_india", "kerala_district",
           "profession", "designation", "company_name", "proposed_by", "seconded_by", "date_of_wedding"]
EXTRA = ["interests", "other_clubs", "emergency_bahrain", "emergency_india", "spouse", "children",
         "associate_member", "vehicles"]


class Details(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    member_number: str | None = None
    title: str | None = None
    name: str | None = None
    cpr: str | None = None
    old_member_number: str | None = None
    date_joined: date | None = None
    date_of_birth: date | None = None
    date_of_wedding: date | None = None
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
    out = {k: getattr(member, k) for k in ["member_number", *COLUMNS]}
    out.update({k: (member.extra or {}).get(k) for k in EXTRA})
    if not allowed(user, "members.edit") and out["cpr"]:
        out["cpr"] = "•••" + out["cpr"][-3:]
    return out


@router.put("/members/{member_number}/details")
def save(member_number: str, body: Details, user: m.User = Depends(require("members.edit")), s: Session = Depends(get_db)):
    member = get_member(s, member_number)
    values = {k: (None if v == "" else v) for k, v in body.model_dump(exclude_unset=True).items() if k != "member_number"}
    number = (body.member_number or "").strip()
    if number and number != member.member_number:
        if not allowed(user, "members.number"):
            raise HTTPException(403, "Only the admin and the Office Secretary can change the member number")
        if len(number) > 20 or s.scalar(select(m.Member.id).where(m.Member.member_number == number)):
            raise HTTPException(409, "This member number is already used or is too long")
        if number.isdigit() and not number.endswith("0"):
            raise HTTPException(422, ENDS)
    if "name" in values and not values["name"]:
        raise HTTPException(422, "Name cannot be empty")
    _check_lengths(values)
    if "cpr" in values and member.cpr and values["cpr"] != member.cpr and not allowed(user, "*"):
        raise HTTPException(403, CPR_FIXED)
    if values.get("cpr") and values["cpr"] != member.cpr:
        _check_cpr(s, values["cpr"], member.id)
    if values.get("vehicles") and values["vehicles"] != (member.extra or {}).get("vehicles"):
        _check_vehicles(s, values["vehicles"])
    before, after, extra = {}, {}, dict(member.extra or {})
    if number and number != member.member_number:
        before["member_number"], after["member_number"], member.member_number = member.member_number, number, number
        s.flush()
        allocate(s, member.id)  # the family numbers follow the main number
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
    return {"changed": sorted(after), "member_number": member.member_number}


class NewMember(Details):
    approver: str | None = Field(None, max_length=100)  # username
    groups: list[int] = Field([], max_length=30)
    joining_fee: Decimal | None = Field(None, gt=0, le=10000, decimal_places=3)
    joining_fee_vat: Literal[0, 10] | None = None


def _sponsor_member(s: Session, text: str, label: str) -> m.Member:
    """The proposer and the seconder are chosen from the members, so the text ends with the member number."""
    found = re.search(r"\(([^()]+)\)\s*$", text)
    member = s.scalar(select(m.Member).where(m.Member.member_number == found[1].strip())) if found else None
    if member is None:
        raise HTTPException(422, f"{label}: choose a member from the list")
    if member.status != "active":
        raise HTTPException(422, f"{label}: {member.name} is not an active member")
    return member


@router.post("/members", status_code=201)
def add(body: NewMember, request: Request, tasks: BackgroundTasks, user: m.User = Depends(require("members.edit")), s: Session = Depends(get_db)):
    values = {k: v for k, v in body.model_dump(exclude={"joining_fee", "joining_fee_vat", "approver", "groups"}).items() if v not in (None, "")}
    needed = {**BASE, **{k: OPTIONAL[k] for k in list_values(s, "required") if k in OPTIONAL}}
    missing = [label for k, label in needed.items() if k not in values]
    if missing:
        raise HTTPException(422, "Please fill in: " + ", ".join(missing))
    if body.joining_fee and body.joining_fee_vat is None:
        raise HTTPException(422, "Joining fee: choose the VAT")
    people = [_sponsor_member(s, values[k], label) for k, label in (("proposed_by", "Proposed by"), ("seconded_by", "Seconded by")) if values.get(k)]
    if len(people) == 2 and people[0].id == people[1].id:
        raise HTTPException(422, "The proposer and the seconder must be two different members")
    number = values.pop("member_number", None)
    if not number:
        number = next_main(s.scalars(select(m.Member.member_number)).all())
    elif number.isdigit() and not number.endswith("0"):
        raise HTTPException(422, ENDS)
    if len(number) > 20 or s.scalar(select(m.Member).where(m.Member.member_number == number)):
        raise HTTPException(409, "This member number is already used or is too long")
    _check_lengths(values)
    _check_cpr(s, values["cpr"])
    if values.get("vehicles"):
        _check_vehicles(s, values["vehicles"])
    values.setdefault("date_joined", today())
    member = m.Member(member_number=number, extra={k: values.pop(k) for k in EXTRA if k in values}, **values)
    if not set(body.groups) <= {g.id for g in all_groups(s)}:
        raise HTTPException(422, "Unknown category")
    put(member, body.groups, vip_id(s))
    wait = must_ask(s, "member", user)
    fee = {"fee": str(body.joining_fee), "vat": body.joining_fee_vat} if body.joining_fee else {}
    if wait:
        member.status = "pending"
    s.add(member)
    s.flush()
    if wait:
        ask(s, "member", member.id, user, body.approver, fee or None)
        s.add(m.MemberStatusEvent(member_id=member.id, status="pending", from_date=today(), reason="New membership waiting for approval", created_by=user.username))
    else:
        join(s, member, fee, user.username)
    audit(s, user.username, "member", member.id, "add", after={"member_number": number, "waiting": wait})
    s.commit()
    if wait:
        return {"member_number": number, "waiting": True}
    after_join(s, member, request, tasks, user.username)
    return {"member_number": number, "waiting": False}
