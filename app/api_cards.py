"""Plastic cards for a card printer such as a Zebra: whose card is not printed yet, what is on the card, and marking it as printed.
The page cardprint.js draws the cards. The QR holds the same number as the card in the app and at the gates."""
import base64
from typing import Literal

import segno
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from . import models as m
from .access_rules import CARD_MAX, person_verdict
from .api_family import card_allowed, child_age, new_code, too_old
from .api_groups import KINDS
from .api_members import today
from .auth import require
from .deps import get_db
from .groups import all_groups, of, vip_id
from .services import apply_expired_holds, audit

router = APIRouter()
CARDS = require("cards.print")
MOST = 50  # in one print
BACK = "This card belongs to Bahrain Keraleeya Samajam. If found, please return it to the BKS office."
COLORS = ("green", "blue", "purple", "red", "black")


def _style(s: Session) -> dict:
    get = lambda k, d: row.value if (row := s.get(m.Setting, k)) else d
    return {"color": get("card_color", "green"), "back": get("card_back", BACK), "category": get("card_category", "1") == "1"}


@router.get("/cards")
def cards(who: Literal["member", "family", "staff"] = "member", printed: Literal["no", "yes", "all"] = "no", group: int | None = None, q: str = "",
          user: m.User = Depends(CARDS), s: Session = Depends(get_db)):
    if apply_expired_holds(s, today()):
        s.commit()
    names, v, word, out = {g.id: g.name for g in all_groups(s)}, vip_id(s), f"%{q.strip()}%", []
    done = lambda col, stmt: stmt if printed == "all" else stmt.where(col.is_not(None) if printed == "yes" else col.is_(None))
    if who == "staff":
        p = m.AccessPerson
        stmt = done(p.printed_on, select(p, p.photo.is_not(None)).where(p.active, or_(p.end.is_(None), p.end >= today())).order_by(p.name))
        for x, pic in s.execute(stmt.where(p.name.ilike(word)) if q.strip() else stmt):
            if group is None or group in (x.groups or []):
                out.append({"key": f"S{x.id}", "name": x.name, "line": KINDS[x.kind], "number": "", "photo": pic, "printed_on": x.printed_on})
    else:
        pictures = set(s.execute(select(m.Photo.member_id, m.Photo.slot)).all())
        M, F, C = m.Member, m.FamilyMember, m.MemberCard
        if who == "member":
            stmt = done(C.printed_on, select(M.id, M.name, M.member_number, M.vip, M.groups, C.printed_on).outerjoin(C, C.member_id == M.id).where(M.status == "active").order_by(M.name))
            find = or_(M.name.ilike(word), M.member_number.ilike(word))
        else:
            stmt = done(F.printed_on, select(M.id, F.name, M.member_number, M.vip, M.groups, F.printed_on, F).join(M, M.id == F.member_id).where(M.status == "active", F.active).order_by(F.name))
            find = or_(F.name.ilike(word), M.member_number.ilike(word), M.name.ilike(word))
        age = child_age(s)
        for r in s.execute(stmt.where(find) if q.strip() else stmt):
            mine = of(r.vip, r.groups, v)
            if group is not None and group not in mine:
                continue
            f = r[6] if who == "family" else None
            if f is not None and f.relation == "child" and not f.exception_reason and (f.date_of_birth is None or too_old(f.date_of_birth, today(), age)):
                continue
            out.append({"key": f"F{f.id}" if f else f"M{r.id}", "name": r.name, "line": ("Spouse" if f.relation == "spouse" else "Child") if f else ", ".join(names[g] for g in mine if g in names),
                        "number": r.member_number, "photo": (r.id, f"f{f.id}" if f else "member") in pictures, "printed_on": r.printed_on})
    return {"total": len(out), "most": MOST, "rows": out[:300], "style": _style(s), "colors": COLORS}


class Keys(BaseModel):
    keys: list[str] = Field(min_length=1, max_length=MOST)


def _row(s: Session, key: str):
    kind, number = key[:1], key[1:]
    table = {"M": m.Member, "F": m.FamilyMember, "S": m.AccessPerson}.get(kind)
    x = s.get(table, int(number)) if table and number.isdigit() and int(number) < 2 ** 31 else None
    if x is None:
        raise HTTPException(404, "A person in the list was not found. Search again.")
    return kind, x


@router.post("/cards/data")
def data(body: Keys, user: m.User = Depends(CARDS), s: Session = Depends(get_db)):
    """What is drawn on each card. A person without a card number, or with an old one the door readers cannot hold, gets a new one now."""
    names, v, out = {g.id: g.name for g in all_groups(s)}, vip_id(s), []
    pic = lambda raw: "data:image/jpeg;base64," + base64.b64encode(raw).decode() if raw else None
    for key in dict.fromkeys(body.keys):
        kind, x = _row(s, key)
        member = x if kind == "M" else s.get(m.Member, x.member_id) if kind == "F" else None
        if member is not None and member.status != "active" or kind == "F" and not card_allowed(s, x)[0] or kind == "S" and not x.active:
            raise HTTPException(409, f"{x.name} is not active, so no card can be printed")
        until = None
        if kind == "M":
            card = s.get(m.MemberCard, x.id)
            if card is None:
                card = m.MemberCard(member_id=x.id, code=new_code("M"))
                s.add(card)
            elif len(card.code) > CARD_MAX:
                card.code, card.printed_on = new_code("M"), None
            photo, line, mine = s.get(m.Photo, (x.id, "member")), "Member", of(x.vip, x.groups, v)
            code, raw = card.code, photo.data if photo else None
        elif kind == "F":
            if len(x.code) > CARD_MAX:
                x.code, x.printed_on = new_code("F"), None
            photo, line, mine = s.get(m.Photo, (x.member_id, f"f{x.id}")), "Associate member", []
            code, raw = x.code, photo.data if photo else None
        else:
            line, mine, code, raw, until = x.detail if x.kind == "staff" and x.detail else KINDS[x.kind], x.groups or [], x.code, x.photo, x.end
        out.append({"key": key, "name": x.name, "line": line, "number": member.member_number if member else None, "category": next((names[g] for g in mine if g in names), None),
                    "since": member.date_joined.year if kind == "M" and member.date_joined else None, "until": until, "blood": getattr(x, "blood_group", None),
                    "photo": pic(raw), "qr": segno.make_qr(code, error="m").svg_data_uri(scale=10, border=0)})
    audit(s, user.username, "system", 0, "cards_open", after={"cards": len(out)})
    s.commit()
    return {"cards": out, "style": _style(s)}


@router.post("/cards/printed")
def printed(body: Keys, user: m.User = Depends(CARDS), s: Session = Depends(get_db)):
    for key in body.keys:
        kind, x = _row(s, key)
        row = s.get(m.MemberCard, x.id) if kind == "M" else x
        if row is not None:
            row.printed_on = today()
            audit(s, user.username, "access_person" if kind == "S" else "member", x.member_id if kind == "F" else x.id, "card_printed", after={"name": x.name})
    s.commit()
    return {"ok": True}


class Style(BaseModel):
    color: Literal[COLORS]
    back: str = Field("", max_length=200)
    category: bool = True


@router.put("/cards/style")
def save_style(body: Style, user: m.User = Depends(CARDS), s: Session = Depends(get_db)):
    for k, v in (("card_color", body.color), ("card_back", body.back.strip()), ("card_category", "1" if body.category else "0")):
        s.merge(m.Setting(key=k, value=v))
    audit(s, user.username, "system", 0, "card_style", after=body.model_dump())
    s.commit()
    return _style(s)
