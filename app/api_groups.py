"""Member categories, and the people who are not members but may enter: staff, guests who stay at BKS, and others."""
import base64
import binascii
import hmac
from datetime import date
from typing import Literal

import segno
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from . import models as m
from .access_rules import clean_plate, person_verdict, split_plates
from .api_family import _sign, new_code
from .api_members import get_member, today
from .auth import current_user, require
from .deps import get_db
from .groups import COLORS, all_groups, of, put, vip_id
from .messaging import phone, whatsapp_link
from .services import audit

router = APIRouter()


# ---- categories ----------------------------------------------------------
class Group(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str = Field(min_length=2, max_length=50)
    color: Literal[COLORS] = "grey"
    no_email: bool = False
    no_whatsapp: bool = False


@router.get("/groups")
def groups(user: m.User = Depends(current_user), s: Session = Depends(get_db)):
    count: dict[int, int] = {}
    v = vip_id(s)
    for vip, ids in s.execute(select(m.Member.vip, m.Member.groups).where(or_(m.Member.vip, m.Member.groups.is_not(None)))):
        for g in of(vip, ids, v):
            count[g] = count.get(g, 0) + 1
    return [{"id": g.id, "name": g.name, "color": g.color, "no_email": g.no_email, "no_whatsapp": g.no_whatsapp, "fixed": g.code == "vip", "members": count.get(g.id, 0)} for g in all_groups(s)]


def _name_free(s: Session, name: str, but: int | None = None):
    if any(g.name.lower() == name.lower() and g.id != but for g in all_groups(s)):
        raise HTTPException(409, "This category is already in the list")


@router.post("/groups", status_code=201)
def add_group(body: Group, user: m.User = Depends(require("users.manage")), s: Session = Depends(get_db)):
    _name_free(s, body.name)
    g = m.MemberGroup(**body.model_dump())
    s.add(g)
    s.flush()
    audit(s, user.username, "system", 0, "category_add", after=body.model_dump())
    s.commit()
    return {"id": g.id}


def _group(s: Session, group_id: int) -> m.MemberGroup:
    g = s.get(m.MemberGroup, group_id)
    if g is None:
        raise HTTPException(404, "No such category")
    return g


@router.put("/groups/{group_id}")
def edit_group(group_id: int, body: Group, user: m.User = Depends(require("users.manage")), s: Session = Depends(get_db)):
    g = _group(s, group_id)
    _name_free(s, body.name, g.id)
    before = {k: getattr(g, k) for k in body.model_dump()}
    for k, v in body.model_dump().items():
        setattr(g, k, v)
    audit(s, user.username, "system", 0, "category", before=before, after=body.model_dump())
    s.commit()
    return {"ok": True}


@router.post("/groups/{group_id}/remove")
def remove_group(group_id: int, user: m.User = Depends(require("users.manage")), s: Session = Depends(get_db)):
    """The members stay. Only this category is taken off them."""
    g = _group(s, group_id)
    if g.code == "vip":
        raise HTTPException(409, "VIP cannot be removed, because the entry mode VIP only uses it")
    row = s.get(m.Setting, "gate_groups")
    used = [d.name for d in s.scalars(select(m.AccessDevice).where(m.AccessDevice.active)) if d.mode == "groups" and g.id in (d.groups or [])]
    if row and str(g.id) in row.value.split(",") and (mode := s.get(m.Setting, "gate_mode")) and mode.value.startswith("groups"):
        used.append("the main entrance")
    if used:
        raise HTTPException(409, "This category is used in the entry mode of " + ", ".join(used) + ". Change that first.")
    n = 0
    for table in (m.Member, m.AccessPerson):
        for x in s.scalars(select(table).where(table.groups.is_not(None))):
            if g.id in (x.groups or []):
                x.groups = [i for i in x.groups if i != g.id] or None
                n += 1
    audit(s, user.username, "system", 0, "category_remove", before={"name": g.name, "people": n})
    s.delete(g)
    s.commit()
    return {"removed_from": n}


class Mine(BaseModel):
    groups: list[int] = Field(max_length=50)


def _known(s: Session, ids: list[int]) -> set[int]:
    if not set(ids) <= {g.id for g in all_groups(s)}:
        raise HTTPException(422, "Unknown category")
    return set(ids)


@router.get("/members/{member_number}/groups")
def member_groups(member_number: str, user: m.User = Depends(require("members.view")), s: Session = Depends(get_db)):
    x = get_member(s, member_number)
    return {"groups": of(x.vip, x.groups, vip_id(s))}


@router.put("/members/{member_number}/groups")
def set_member_groups(member_number: str, body: Mine, user: m.User = Depends(require("members.edit")), s: Session = Depends(get_db)):
    x, v, ids = get_member(s, member_number), vip_id(s), _known(s, body.groups)
    before = of(x.vip, x.groups, v)
    put(x, list(ids), v)
    audit(s, user.username, "member", x.id, "categories", before={"groups": before}, after={"groups": sorted(ids)})
    s.commit()
    return {"ok": True}


class Many(BaseModel):
    keys: list[str] = Field(min_length=1, max_length=50000)  # as in the member search: M12. Associates follow their member
    group: int
    on: bool


@router.post("/groups/members")
def set_many(body: Many, user: m.User = Depends(require("members.edit")), s: Session = Depends(get_db)):
    """Put the selected members in one category, or take them out."""
    _known(s, [body.group])
    v, n = vip_id(s), 0
    ids = [int(k[1:]) for k in body.keys if k[:1] == "M" and k[1:].isdigit()]
    for part in (ids[i:i + 500] for i in range(0, len(ids), 500)):
        for x in s.scalars(select(m.Member).where(m.Member.id.in_(part))):
            now = set(of(x.vip, x.groups, v))
            new = now | {body.group} if body.on else now - {body.group}
            if new != now:
                put(x, list(new), v)
                n += 1
    audit(s, user.username, "system", 0, "category_members", after={"category": s.get(m.MemberGroup, body.group).name, "on": body.on, "members": n})
    s.commit()
    return {"changed": n, "skipped": len(body.keys) - len(ids)}


# ---- staff and guests ----------------------------------------------------
KINDS = {"staff": "Staff", "resident": "Guest staying at BKS", "other": "Other person"}


class Person(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    kind: Literal["staff", "resident", "other"]
    name: str = Field(min_length=2, max_length=200)
    mobile: str | None = Field(None, max_length=30)
    detail: str | None = Field(None, max_length=200)
    plates: str | None = Field(None, max_length=200)
    start: date | None = None
    end: date | None = None
    always: bool = True
    groups: list[int] = Field([], max_length=50)
    photo: str | None = Field(None, max_length=900_000)  # base64 of a JPEG; empty: as it is


def _read(s: Session, body: Person) -> dict:
    v = body.model_dump(exclude={"photo"})
    v["start"] = body.start or today()
    if body.kind == "resident" and body.end is None:
        raise HTTPException(422, "Choose the last day of the stay")
    if body.end and body.end < v["start"]:
        raise HTTPException(422, "The last day is before the first day")
    if body.mobile and phone(body.mobile) is None:
        raise HTTPException(422, "Write a correct mobile number with the country code")
    v["plates"] = ", ".join(split_plates(body.plates)) or None
    v["groups"] = sorted(_known(s, body.groups)) or None
    v["mobile"], v["detail"] = body.mobile or None, body.detail or None
    if body.photo:
        try:
            data = base64.b64decode(body.photo, validate=True)
        except binascii.Error:
            data = b""
        if not data.startswith(b"\xff\xd8\xff"):
            raise HTTPException(422, "The photo must be a JPEG image")
        v["photo"] = data
    return v


def person_link(x: m.AccessPerson) -> str:
    return f"/static/cards.html#p={x.code}&t={_sign(x.code)}"


def _show(x: m.AccessPerson) -> dict:
    v = person_verdict(x, today())
    return {"id": x.id, "kind": x.kind, "kind_name": KINDS[x.kind], "name": x.name, "mobile": x.mobile, "detail": x.detail, "plates": x.plates, "start": x.start, "end": x.end, "always": x.always,
            "groups": x.groups or [], "active": x.active, "allowed": v.allowed, "reason": v.reason, "link": person_link(x), "code": x.code, "chip": x.chip, "printed_on": x.printed_on, "by": x.created_by}


@router.get("/access/persons")
def persons(kind: Literal["", "staff", "resident", "other"] = "", old: bool = False, q: str = "", user: m.User = Depends(require("access.view")), s: Session = Depends(get_db)):
    p = m.AccessPerson
    stmt = select(p).order_by(p.name)
    if kind:
        stmt = stmt.where(p.kind == kind)
    live = p.active & (p.end.is_(None) | (p.end >= today()))
    stmt = stmt.where(~live if old else live)
    if q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(p.name.ilike(like), p.mobile.ilike(like), p.detail.ilike(like), p.plates.ilike(f"%{clean_plate(q) or q.strip()}%")))
    return [_show(x) for x in s.scalars(stmt.limit(500))]


@router.post("/access/persons", status_code=201)
def add_person(body: Person, user: m.User = Depends(require("access.manage")), s: Session = Depends(get_db)):
    x = m.AccessPerson(**_read(s, body), code=new_code("S"), created_by=user.username)
    s.add(x)
    s.flush()
    audit(s, user.username, "access_person", x.id, "add", after={"kind": x.kind, "name": x.name, "start": str(x.start), "end": str(x.end or "")})
    s.commit()
    return _show(x)


def _person(s: Session, person_id: int) -> m.AccessPerson:
    x = s.get(m.AccessPerson, person_id)
    if x is None:
        raise HTTPException(404, "Not found")
    return x


@router.put("/access/persons/{person_id}")
def edit_person(person_id: int, body: Person, user: m.User = Depends(require("access.manage")), s: Session = Depends(get_db)):
    x, v = _person(s, person_id), _read(s, body)
    look = lambda: {k: str(getattr(x, k)) for k in v if k != "photo"}
    before = look()
    for k, new in v.items():
        setattr(x, k, new)
    audit(s, user.username, "access_person", x.id, "edit", before=before, after=look())
    s.commit()
    return _show(x)


@router.post("/access/persons/{person_id}/{action}")
def act(person_id: int, action: Literal["stop", "start", "new-card"], user: m.User = Depends(require("access.manage")), s: Session = Depends(get_db)):
    """Stop or start the access, or give a new card when the old one is lost."""
    x = _person(s, person_id)
    if action == "new-card":
        x.code, x.printed_on, x.chip = new_code("S"), None, None
    else:
        x.active = action == "start"
    audit(s, user.username, "access_person", x.id, action.replace("-", "_"), after={"name": x.name})
    s.commit()
    return _show(x)


@router.get("/access/persons/{person_id}/pass")
def pass_link(person_id: int, base: str = "", user: m.User = Depends(require("access.view")), s: Session = Depends(get_db)):
    """A private link with the QR, and WhatsApp opened with the text ready."""
    x = _person(s, person_id)
    to, url = phone(x.mobile), (base if base.startswith("https://") or base.startswith("http://") else "") + person_link(x)
    return {"url": person_link(x), "whatsapp": whatsapp_link(to, f"Dear {x.name},\n\nThis is your entry pass for Bahrain Keraleeya Samajam"
                                                             + (f", until {x.end:%d/%m/%Y}" if x.end else "") + f". Show the QR code at the gate:\n{url}") if to else None}


@router.get("/public/pass")
def public_pass(c: str, t: str, s: Session = Depends(get_db)):
    x = s.scalar(select(m.AccessPerson).where(m.AccessPerson.code == c))
    if x is None or not hmac.compare_digest(t, _sign(c)) or not x.active or x.end and x.end < today():
        raise HTTPException(404, "This pass does not work any more")
    dates = f"{x.start:%d/%m/%Y} to {x.end:%d/%m/%Y}" if x.end else ""
    return [{"name": x.name, "line": " · ".join(filter(None, (KINDS[x.kind], dates))), "qr": segno.make_qr(x.code).svg_data_uri(scale=8)}]
