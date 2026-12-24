"""Lists the admin sets up, and which details are required when a member is added."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from . import models as m
from .auth import current_user, require
from .deps import get_db
from .services import audit

router = APIRouter()
KINDS = {  # kind: (label, starting values)
    "title": ("Member titles", ["Mr", "Mrs", "Ms", "Dr"]),
    "education": ("Education levels", ["Degree", "Post graduation", "B.Tech", "+2", "10th", "Nil"]),
    "profession": ("Professions", ["Accounts", "Business", "Engineering", "Medical", "Teaching"]),
    "designation": ("Designations", []),
    "interests": ("Interests", ["Committee", "Sports", "Cultural events"]),
    "other_clubs": ("Other clubs", []),
    "school": ("Schools", ["Indian School Bahrain", "New Millennium School", "Asian School Bahrain", "New Indian School", "Bhavans Bahrain Indian School", "Ibn Al Hytham Islamic School",
                             "Al Noor International School", "College or university", "Not at school yet"]),
    "venue": ("Event venues", ["DJ Hall", "Baburajan Hall", "Faruk Almoayyed Hall"]),
    "facility": ("Event facilities", ["Sound system", "Projector", "Stage", "Extra chairs"]),
    "invoice_type": ("Invoice types", ["Signboard / advertisement", "Event sponsorship", "General sponsorship", "Member contribution", "Programme receivable", "Joining fee", "Other"]),
    "voucher_about": ("Voucher purposes", []),
}
# Always required: the office cannot work without these. The rest is the admin's choice.
BASE = {"name": "Name", "cpr": "CPR", "email": "Email", "mobile": "Mobile", "whatsapp": "WhatsApp"}
OPTIONAL = {"title": "Title", "date_of_birth": "Date of birth", "blood_group": "Blood group", "education": "Highest education", "address_bahrain": "Bahrain address",
            "address_india": "India address", "kerala_district": "Kerala district", "emergency_bahrain": "Emergency contact in Bahrain",
            "emergency_india": "Emergency contact in India", "profession": "Profession", "designation": "Designation", "company_name": "Company",
            "proposed_by": "Proposed by", "seconded_by": "Seconded by", "interests": "Interests"}
START_REQUIRED = ["date_of_birth", "emergency_bahrain", "emergency_india", "proposed_by", "seconded_by"]


def seed_lists(s: Session):
    """First start only. Later the lists are whatever the admin made them, even empty."""
    if s.get(m.Setting, "schools_seeded") is None:  # a list that was added later
        if not values(s, "school"):
            s.add_all(m.ListItem(kind="school", value=v, sort=i) for i, v in enumerate(KINDS["school"][1]))
        s.add(m.Setting(key="schools_seeded", value="1"))
    if s.get(m.Setting, "lists_seeded"):
        return
    for kind, (_, start) in [*((k, v) for k, v in KINDS.items() if k != "school"), ("required", ("", START_REQUIRED))]:
        for i, v in enumerate(start):
            s.add(m.ListItem(kind=kind, value=v, sort=i))
    if s.scalar(select(m.Desk.id).limit(1)) is None:
        for name in ("Norka Desk", "Padasala", "Sadhya"):
            d = m.Desk(name=name)
            s.add(d)
            s.flush()
            s.add(m.ListItem(kind=f"desk:{d.id}", value=name, sort=0))
    s.add(m.Setting(key="lists_seeded", value="1"))


def values(s: Session, kind: str) -> list[str]:
    return s.scalars(select(m.ListItem.value).where(m.ListItem.kind == kind).order_by(m.ListItem.sort, m.ListItem.id)).all()


def replace(s: Session, kind: str, items: list[str]):
    s.execute(delete(m.ListItem).where(m.ListItem.kind == kind))
    clean = list(dict.fromkeys(v.strip()[:200] for v in items if v.strip()))
    s.add_all(m.ListItem(kind=kind, value=v, sort=i) for i, v in enumerate(clean))
    return clean


@router.get("/lists")
def lists(user: m.User = Depends(current_user), s: Session = Depends(get_db)):
    """Everything a form needs, in one call."""
    out = {k: [] for k in KINDS}
    for kind, value in s.execute(select(m.ListItem.kind, m.ListItem.value).order_by(m.ListItem.sort, m.ListItem.id)):
        if kind in out:
            out[kind].append(value)
    used = s.scalars(select(m.Member.company_name).where(m.Member.company_name.is_not(None)).distinct()).all()
    out["company"] = sorted({c.strip() for c in used if c and c.strip()}, key=str.lower)
    out["required"] = [*BASE, *(k for k in values(s, "required") if k in OPTIONAL)]
    return out


@router.get("/settings/lists")
def settings(user: m.User = Depends(require("users.manage")), s: Session = Depends(get_db)):
    return {"lists": [{"kind": k, "label": label, "values": values(s, k)} for k, (label, _) in KINDS.items()],
            "required": {"always": list(BASE.values()), "choice": [{"key": k, "label": v, "on": k in set(values(s, "required"))} for k, v in OPTIONAL.items()]}}


class Items(BaseModel):
    values: list[str] = Field(max_length=500)


@router.put("/settings/lists/{kind}")
def save(kind: str, body: Items, user: m.User = Depends(require("users.manage")), s: Session = Depends(get_db)):
    if kind != "required" and kind not in KINDS or kind == "required" and not set(body.values) <= set(OPTIONAL):
        raise HTTPException(422, "Unknown list")
    before = values(s, kind)
    after = replace(s, kind, body.values)
    audit(s, user.username, "system", 0, "list_" + kind, before={"values": before}, after={"values": after})
    s.commit()
    return {"values": after}
