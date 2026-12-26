"""BKS Elite: the member keeps the own details and the details of the family up to date.
Saved at once: contact, address, work, interests, vehicles and so on.
Needs approval: a new child or spouse (the membership number and the card are made then) and a new photo, because it is on the card.
Never from the app: the name, the CPR and the membership number."""
import base64
import binascii
import re
from datetime import date

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import api_me, mailer, models as m
from .api_approvals import NEED
from .api_details import EXTRA, _check_lengths, _check_vehicles
from .api_family import Person as NewPerson, _check_child, _family, answers, add_person
from .api_library import _setting
from .api_lists import BASE, OPTIONAL, values as list_values
from .api_me import Person, main_only, signed_in, today
from .api_photos import data_url
from .auth import require
from .deps import get_db
from .messaging import number
from .numbers import number_of
from .services import audit

router = APIRouter()
OWN = ["title", "date_of_birth", "blood_group", "education", "mobile", "whatsapp", "phone", "email", "address_bahrain", "address_india", "kerala_district", "emergency_bahrain", "emergency_india",
       "profession", "designation", "company_name", "interests", "other_clubs", "vehicles"]
FAMILY = ["mobile", "whatsapp", "email", "blood_group", "education", "profession", "designation", "company_name", "working", "interests", "school"]
LISTS = ("title", "education", "profession", "designation", "interests", "other_clubs", "school")
MOST_WAITING = 5


def _hide(cpr: str | None) -> str | None:
    return "•••" + cpr[-3:] if cpr else None


def _person(s: Session, member: m.Member, f: m.FamilyMember) -> dict:
    return {"id": f.id, "relation": f.relation, "name": f.name, "number": number_of(member.member_number, f.digit), "date_of_birth": f.date_of_birth, "cpr": _hide(f.cpr),
            "photo": data_url(s, member.id, f"f{f.id}"), **{k: getattr(f, k) for k in FAMILY}}


def requests_of(s: Session, member: m.Member, family: m.FamilyMember | None = None) -> list[dict]:
    q = select(m.MemberRequest, m.Approval).join(m.Approval, (m.Approval.kind == "request") & (m.Approval.ref_id == m.MemberRequest.id)).where(
        m.MemberRequest.member_id == member.id, m.Approval.status != "withdrawn")
    if family:
        q = q.where(m.MemberRequest.family_id == family.id, m.MemberRequest.what == "photo")
    return [{"id": r.id, "what": r.what, "name": r.name, "relation": (r.data or {}).get("relation"), "day": a.asked_on, "status": a.status, "note": a.note if a.status == "refused" else None}
            for r, a in s.execute(q.order_by(m.MemberRequest.id.desc()).limit(8))]


@router.get("/member-app/details")
def my_details(who: Person = Depends(signed_in), s: Session = Depends(get_db)):
    member, lists = who.member, {k: list_values(s, k) for k in LISTS}
    if who.family:
        return {"family": True, "lists": lists, "people": [_person(s, member, who.family)], "requests": requests_of(s, member, who.family)}
    extra = member.extra or {}
    return {"family": False, "lists": lists, "name": member.name, "number": member.member_number, "cpr": _hide(member.cpr), "joined": member.date_joined, "photo": data_url(s, member.id, "member"),
            "details": {k: extra.get(k) if k in EXTRA else getattr(member, k) for k in OWN}, "required": _required(s), "vehicle_limit": int(_setting(s, "vehicle_limit", "3")),
            "people": [_person(s, member, f) for f in sorted(_family(s, member.id), key=lambda f: (f.relation != "spouse", f.digit or 99))], "requests": requests_of(s, member)}


def _required(s: Session) -> dict[str, str]:
    return {k: v for k, v in {**BASE, **{k: OPTIONAL[k] for k in list_values(s, "required") if k in OPTIONAL}}.items() if k in OWN}


class Own(BaseModel):
    """Only these can be sent. A name, CPR or membership number is refused, not ignored."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str | None = None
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
    emergency_bahrain: str | None = None
    emergency_india: str | None = None
    profession: str | None = None
    designation: str | None = None
    company_name: str | None = None
    interests: str | None = None
    other_clubs: str | None = None
    vehicles: str | None = None


def _check_email(s: Session, member: m.Member, email: str, family: m.FamilyMember | None):
    """The email is the login. Two people with the same email could both no longer sign in."""
    if not re.fullmatch(r"[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+", email):
        raise HTTPException(422, "Write a correct email address")
    low = email.lower()
    main = s.scalar(select(m.Member.id).where(func.lower(func.trim(m.Member.email)) == low, m.Member.id != (0 if family else member.id), m.Member.status != "left").limit(1))
    other = s.scalar(select(m.FamilyMember.id).where(func.lower(func.trim(m.FamilyMember.email)) == low, m.FamilyMember.active, m.FamilyMember.id != (family.id if family else 0)).limit(1))
    if main or other:
        raise HTTPException(409, "This email cannot be used, because another person has it. Each person needs an own email.")


def _check_phone(values: dict):
    for k in ("mobile", "whatsapp", "phone"):
        if values.get(k) and not re.fullmatch(r"\+?[\d ()\-/]{6,30}", values[k]):
            raise HTTPException(422, "Write the telephone number with digits only")


def _tell_old_email(tasks: BackgroundTasks, s: Session, name: str, old: str | None):
    """So a person notices when somebody else changed the login."""
    if old and mailer.ready() and number(s, "msg_email_on"):
        tasks.add_task(api_me.send_mail, old.strip(), "Your email at BKS was changed", f"Dear {name},\n\nThe email of your BKS Elite login was changed in the app. If this was not you, please contact the BKS office.\n")


@router.put("/member-app/details")
def save_own(body: Own, tasks: BackgroundTasks, member: m.Member = Depends(main_only), s: Session = Depends(get_db)):
    values = {k: v or None for k, v in body.model_dump(exclude_unset=True).items()}
    extra, before, after, old_email = dict(member.extra or {}), {}, {}, member.email
    now = lambda k: extra.get(k) if k in EXTRA else getattr(member, k)
    values = {k: v for k, v in values.items() if v != (now(k) or None)}
    for k, label in _required(s).items():
        if k in values and values[k] is None:
            raise HTTPException(422, f"{label} cannot be empty")
    _check_lengths(values)
    _check_phone(values)
    if values.get("date_of_birth") and values["date_of_birth"] > today():
        raise HTTPException(422, "The date of birth is after today")
    if values.get("email"):
        _check_email(s, member, values["email"], None)
    if values.get("vehicles"):
        _check_vehicles(s, values["vehicles"])
    for k, v in values.items():
        before[k], after[k] = (str(x) if x is not None else None for x in (now(k), v))
        if k in EXTRA:
            extra[k] = v
        else:
            setattr(member, k, v)
    if after:
        member.extra = extra
        audit(s, "member-app", "member", member.id, "edit", before=before, after=after)
        if "email" in after:
            _tell_old_email(tasks, s, member.name, old_email)
        s.commit()
    return {"changed": sorted(after)}


class OwnFamily(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    mobile: str | None = Field(None, max_length=20)
    whatsapp: str | None = Field(None, max_length=20)
    email: str | None = Field(None, max_length=200)
    blood_group: str | None = Field(None, max_length=5)
    education: str | None = Field(None, max_length=50)
    profession: str | None = Field(None, max_length=100)
    designation: str | None = Field(None, max_length=100)
    company_name: str | None = Field(None, max_length=200)
    working: bool | None = None
    interests: str | None = Field(None, max_length=500)
    school: str | None = Field(None, max_length=200)


def _mine(s: Session, who: Person, family_id: int) -> m.FamilyMember:
    f = s.get(m.FamilyMember, family_id)
    if f is None or not f.active or f.member_id != who.member.id or who.family and who.family.id != f.id:
        raise HTTPException(404, "Not found")
    return f


@router.put("/member-app/family/{family_id}")
def save_family(family_id: int, body: OwnFamily, tasks: BackgroundTasks, who: Person = Depends(signed_in), s: Session = Depends(get_db)):
    """The main member for the whole family, a spouse or child for the own details."""
    f = _mine(s, who, family_id)
    values = {k: v if isinstance(v, bool) else v or None for k, v in body.model_dump(exclude_unset=True).items() if k not in (("school",) if f.relation == "spouse" else ("working", "company_name", "profession", "designation"))}
    if values.get("working") is False:
        values.update(company_name=None, profession=None, designation=None)
    values = {k: v for k, v in values.items() if v != getattr(f, k)}
    get = lambda k: values.get(k, getattr(f, k))
    if f.relation == "spouse" and "company_name" in values and not values["company_name"] and get("working"):
        raise HTTPException(422, "Write the company")
    for k, label in (("interests", "Areas of interest"),) if f.relation == "spouse" else (("school", "School"),):
        if k in values and not values[k]:
            raise HTTPException(422, f"{label} cannot be empty")
    if who.family and "email" in values and not values["email"]:
        raise HTTPException(422, "Email cannot be empty, because you sign in with it")
    _check_phone(values)
    if values.get("email"):
        _check_email(s, who.member, values["email"], f)
    before, after, old_email = {}, {}, f.email
    for k, v in values.items():
        before[k], after[k] = (str(x) if x is not None else None for x in (getattr(f, k), v))
        setattr(f, k, v)
    if after:
        audit(s, "member-app", "member", f.member_id, "family_edit", before=before, after={"family": f.id, **after})
        if "email" in after:
            _tell_old_email(tasks, s, f.name, old_email)
        s.commit()
    return {"changed": sorted(after)}


# ---- requests ------------------------------------------------------------
def _picture(text: str | None) -> bytes | None:
    if not text:
        return None
    try:
        data = base64.b64decode(text, validate=True)
    except binascii.Error:
        data = b""
    if not data.startswith(b"\xff\xd8\xff"):
        raise HTTPException(422, "The photo must be a picture")
    return data


def _send(s: Session, r: m.MemberRequest) -> dict:
    s.add(r)
    s.flush()
    s.add(m.Approval(kind="request", ref_id=r.id, asked_by="member-app", asked_on=today()))
    audit(s, "member-app", "member", r.member_id, "request", after={"what": r.what, "name": r.name})
    s.commit()
    return {"id": r.id}


def _waiting(s: Session, member: m.Member) -> list[m.MemberRequest]:
    s.execute(select(m.Member.id).where(m.Member.id == member.id).with_for_update())  # a double press sends it once
    rows = s.scalars(select(m.MemberRequest).join(m.Approval, (m.Approval.kind == "request") & (m.Approval.ref_id == m.MemberRequest.id))
                     .where(m.MemberRequest.member_id == member.id, m.Approval.status == "pending")).all()
    if len(rows) >= MOST_WAITING:
        raise HTTPException(409, f"{MOST_WAITING} requests wait already. Please wait for the office first.")
    return rows


def _same(name: str) -> str:
    return " ".join(name.lower().split())


def _check_person(s: Session, member: m.Member, body: NewPerson):
    """The same questions as in the office."""
    family = _family(s, member.id)
    if body.relation == "spouse" and any(f.relation == "spouse" for f in family):
        raise HTTPException(409, "A spouse is already in your family list. Please contact the office.")
    if body.relation == "child":
        _check_child(s, body.date_of_birth)
        if any(f.relation == "child" and _same(f.name) == _same(body.name) and f.date_of_birth == body.date_of_birth for f in family):
            raise HTTPException(409, "This child is already in your family list")
    answers(body.relation, body)


class FamilyRequest(NewPerson):
    image: str | None = Field(None, max_length=900_000)


@router.post("/member-app/requests/family", status_code=201)
def ask_family(body: FamilyRequest, member: m.Member = Depends(main_only), s: Session = Depends(get_db)):
    waiting, picture = _waiting(s, member), _picture(body.image)
    _check_person(s, member, body)
    _check_phone(body.model_dump())
    if body.email:
        _check_email(s, member, body.email, m.FamilyMember(id=0))
    for r in waiting:
        if r.what == "family" and (body.relation == r.data["relation"] == "spouse" or _same(r.name) == _same(body.name)):
            raise HTTPException(409, "This request was already sent and waits for the office")
    return _send(s, m.MemberRequest(member_id=member.id, what="family", name=body.name, data=body.model_dump(mode="json", exclude={"image"}), picture=picture))


class PhotoRequest(BaseModel):
    family_id: int | None = None
    image: str = Field(max_length=900_000)


@router.post("/member-app/requests/photo", status_code=201)
def ask_photo(body: PhotoRequest, who: Person = Depends(signed_in), s: Session = Depends(get_db)):
    if who.family and body.family_id != who.family.id:
        raise HTTPException(404, "Not found")
    f, picture = _mine(s, who, body.family_id) if body.family_id else None, _picture(body.image)
    if picture is None:
        raise HTTPException(422, "Choose the photo first")
    if any(r.what == "photo" and r.family_id == body.family_id for r in _waiting(s, who.member)):
        raise HTTPException(409, "A new photo for this person already waits for the office")
    return _send(s, m.MemberRequest(member_id=who.member.id, family_id=f.id if f else None, what="photo", name=(f or who.member).name, picture=picture))


@router.post("/member-app/requests/{request_id}/withdraw")
def take_back(request_id: int, who: Person = Depends(signed_in), s: Session = Depends(get_db)):
    r = s.get(m.MemberRequest, request_id)
    if r is None or r.member_id != who.member.id or who.family and r.family_id != who.family.id:
        raise HTTPException(404, "Not found")
    a = s.scalar(select(m.Approval).where(m.Approval.kind == "request", m.Approval.ref_id == r.id).with_for_update())
    if a.status != "pending":
        raise HTTPException(409, "The office already answered this one")
    a.status, r.picture = "withdrawn", None
    audit(s, "member-app", "member", r.member_id, "request_taken_back", after={"what": r.what, "name": r.name})
    s.commit()
    return {"ok": True}


# ---- the office ----------------------------------------------------------
def row_of(s: Session, a: m.Approval) -> dict | None:
    """For the Approvals page."""
    r = s.get(m.MemberRequest, a.ref_id)
    x = r and s.get(m.Member, r.member_id)
    if x is None:
        return None
    f = s.get(m.FamilyMember, r.family_id) if r.family_id else None
    d, warn = r.data or {}, []
    if r.what == "family" and a.status == "pending":
        if d.get("cpr"):
            main = s.scalar(select(m.Member.member_number).where(m.Member.cpr == d["cpr"]).limit(1))
            other = s.execute(select(m.FamilyMember.name, m.Member.member_number).join(m.Member, m.Member.id == m.FamilyMember.member_id).where(m.FamilyMember.cpr == d["cpr"], m.FamilyMember.active).limit(1)).first()
            if main or other:
                warn.append(f"This CPR already belongs to {'member ' + main if main else f'{other[0]}, family of {other[1]}'}.")
    return {"request": r.id, "what": r.what, "number": x.member_number, "name": x.name, "mobile": x.mobile, "person": r.name, "data": d, "warn": warn, "picture": r.picture is not None,
            "family_id": r.family_id, "given": number_of(x.member_number, f.digit) if f else None}


@router.get("/member-requests/{request_id}/pictures")
def pictures(request_id: int, user: m.User = Depends(require(NEED["request"])), s: Session = Depends(get_db)):
    """The new photo, and the one it replaces."""
    r = s.get(m.MemberRequest, request_id)
    if r is None or r.picture is None:
        raise HTTPException(404, "The photo is no longer kept here")
    return {"new": "data:image/jpeg;base64," + base64.b64encode(r.picture).decode(), "old": data_url(s, r.member_id, f"f{r.family_id}" if r.family_id else "member") if r.what == "photo" else None}


def decide(s: Session, a: m.Approval, user: m.User, approve: bool) -> str | None:
    """Approve or refuse. Returns the new membership number. The caller commits."""
    r = s.get(m.MemberRequest, a.ref_id)
    member = s.get(m.Member, r.member_id)
    given = None
    if approve:
        if member.status != "active":
            raise HTTPException(409, "This member is not active, so nothing can be added. Refuse the request with a note.")
        s.execute(select(m.Member.id).where(m.Member.id == member.id).with_for_update())
        if r.what == "family":
            body = NewPerson(**r.data)
            _check_person(s, member, body)
            f = add_person(s, member, body, user.username)
            r.family_id, given = f.id, number_of(member.member_number, f.digit)
        elif r.family_id and not s.get(m.FamilyMember, r.family_id).active:
            raise HTTPException(409, "This person is no longer in the family list")
        if r.picture:
            slot = f"f{r.family_id}" if r.family_id else "member"
            s.merge(m.Photo(member_id=member.id, slot=slot, data=r.picture))
            audit(s, user.username, "member", member.id, "photo", after={"slot": slot, "from": "member-app"})
    r.picture = None  # it is the photo of the person now, or it was refused
    audit(s, user.username, "member", member.id, "request_" + a.status, after={"what": r.what, "name": r.name, "number": given, "note": a.note})
    return given
