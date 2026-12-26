"""Photos, kept in the database. The browser shrinks them to about 100 KB first."""
import base64
import binascii
import re

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import models as m
from .api_members import get_member
from .auth import require
from .deps import get_db
from .services import audit

router = APIRouter()


def data_url(s: Session, member_id: int, slot: str) -> str | None:
    row = s.get(m.Photo, (member_id, slot))
    return "data:image/jpeg;base64," + base64.b64encode(row.data).decode() if row else None


@router.get("/members/{member_number}/photos")
def photos(member_number: str, user: m.User = Depends(require("members.view")), s: Session = Depends(get_db)):
    member = get_member(s, member_number)
    return {slot: data_url(s, member.id, slot)
            for slot in s.scalars(select(m.Photo.slot).where(m.Photo.member_id == member.id))}


class Upload(BaseModel):
    image: str = Field(max_length=900_000)  # base64 of a JPEG


@router.put("/members/{member_number}/photos/{slot}")
def save(member_number: str, slot: str, body: Upload, user: m.User = Depends(require("members.edit")), s: Session = Depends(get_db)):
    member = get_member(s, member_number)
    if slot not in ("member", "family"):
        f = slot[1:].isdigit() and slot[0] == "f" and s.get(m.FamilyMember, int(slot[1:]))
        if not f or f.member_id != member.id:
            raise HTTPException(422, "Unknown photo type")
    try:
        data = base64.b64decode(body.image, validate=True)
    except binascii.Error:
        data = b""
    if not data.startswith(b"\xff\xd8\xff"):
        raise HTTPException(422, "The photo must be a JPEG image")
    s.merge(m.Photo(member_id=member.id, slot=slot, data=data))
    audit(s, user.username, "member", member.id, "photo", after={"slot": slot})
    s.commit()
    return {"ok": True}


class Names(BaseModel):
    names: list[str] = Field(max_length=10000)


@router.post("/photos/match")
def match(body: Names, user: m.User = Depends(require("members.edit")), s: Session = Depends(get_db)):
    """Match file names to members: member number first, then CPR, then old number.
    After the number: _spouse, _family, or the name of a spouse or child. _associate is the old word for the spouse."""
    rows = s.execute(select(m.Member.id, m.Member.member_number, m.Member.cpr, m.Member.old_member_number, m.Member.name)).all()
    have = set(s.execute(select(m.Photo.member_id, m.Photo.slot)).all())
    lookups = []
    for field in ("member_number", "cpr", "old_member_number"):
        table = {}
        for r in rows:
            if getattr(r, field):
                table.setdefault(getattr(r, field).strip().lower(), []).append(r)
        lookups.append(table)
    people: dict[int, list] = {}
    for f in s.scalars(select(m.FamilyMember).where(m.FamilyMember.active)):
        people.setdefault(f.member_id, []).append(f)
    plain = lambda text: re.sub(r"[^\w]+", "_", text.lower()).strip("_")
    out = []
    for name in body.names:
        key, _, who = name.rsplit(".", 1)[0].strip().lower().partition("_")
        slot = "family" if who == "family" else "member"
        found = next((t[key] for t in lookups if key in t), [])
        if len(found) == 1:
            r, shown = found[0], found[0].name
            if who and who != "family":
                f = [x for x in people.get(r.id, []) if x.relation == "spouse"] if who in ("spouse", "associate") else [x for x in people.get(r.id, []) if plain(x.name) == plain(who)]
                if len(f) != 1:
                    out.append({"file": name, "problem": f"{r.name} has no spouse in the family list" if who in ("spouse", "associate") else f"{r.name} has no family member with this name"})
                    continue
                slot, shown = f"f{f[0].id}", f"{f[0].name} ({f[0].relation} of {r.name})"
            out.append({"file": name, "member_number": r.member_number, "name": shown, "slot": slot,
                        "exists": (r.id, slot) in have})
        else:
            out.append({"file": name, "problem": "matches several members" if found else "no member found"})
    return out
