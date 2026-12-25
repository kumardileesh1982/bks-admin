"""Notices, hall screens (slideshow), and the link for the separate Padasala system."""
import hashlib
import secrets
import time
from datetime import date, timedelta
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from . import models as m, wishes
from .api_desks import unsettled
from .api_members import METHODS, get_member, today
from .api_offers import KINDS, Upload, limits, running, save_picture
from .api_photos import data_url
from .auth import require, require_any
from .billing import ZERO, money
from .deps import get_db
from .services import audit, next_number, outstanding, paid_up_to

router = APIRouter()
MANAGE = require("displays.manage")
PARTS = {"events": 10, "offers": 8, "notices": 8, "sponsors": 6}
WISH = {"joined": "Welcome to our new members", "birthdays": "Happy birthday", "weddings": "Happy wedding anniversary"}


# ---- notices -------------------------------------------------------------
class NoticeIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    title: str = Field(min_length=2, max_length=200)
    body: str | None = Field(None, max_length=1000)
    start_date: date
    end_date: date


def _pictures(s: Session, kind: str) -> set[int]:
    return set(s.scalars(select(m.Picture.owner_id).where(m.Picture.kind == kind)))


def notices_now(s: Session) -> list[dict]:
    day, have = today(), _pictures(s, "notice")
    return [{"title": n.title, "body": n.body, "picture": f"/public/pictures/notice/{n.id}" if n.id in have else None}
            for n in s.scalars(select(m.Notice).where(m.Notice.start_date <= day, m.Notice.end_date >= day).order_by(m.Notice.start_date.desc(), m.Notice.id.desc()))]


@router.get("/notices")
def notices(user: m.User = Depends(MANAGE), s: Session = Depends(get_db)):
    have = _pictures(s, "notice")
    return [{"id": n.id, "title": n.title, "body": n.body, "start_date": n.start_date, "end_date": n.end_date, "picture": n.id in have, "now": n.start_date <= today() <= n.end_date}
            for n in s.scalars(select(m.Notice).order_by(m.Notice.end_date.desc(), m.Notice.id.desc()).limit(100))]


def _save_notice(s: Session, n: m.Notice, body: NoticeIn, user: m.User) -> dict:
    if body.end_date < body.start_date:
        raise HTTPException(422, "The end date is before the start date")
    for k, v in body.model_dump().items():
        setattr(n, k, v)
    s.add(n)
    s.flush()
    audit(s, user.username, "notice", n.id, "save", after={"title": n.title})
    s.commit()
    return {"id": n.id}


@router.post("/notices", status_code=201)
def add_notice(body: NoticeIn, user: m.User = Depends(MANAGE), s: Session = Depends(get_db)):
    return _save_notice(s, m.Notice(), body, user)


@router.put("/notices/{notice_id}")
def edit_notice(notice_id: int, body: NoticeIn, user: m.User = Depends(MANAGE), s: Session = Depends(get_db)):
    n = s.get(m.Notice, notice_id)
    if n is None:
        raise HTTPException(404, "No such notice")
    return _save_notice(s, n, body, user)


@router.put("/pictures/{kind}/{owner_id}")
def set_picture(kind: Literal["notice", "party"], owner_id: int, body: Upload, user: m.User = Depends(require_any("displays.manage", "billing.manage")), s: Session = Depends(get_db)):
    if s.get(m.Notice if kind == "notice" else m.Party, owner_id) is None:
        raise HTTPException(404, "Not found")
    save_picture(s, kind, owner_id, body)
    s.commit()
    return {"ok": True}


# ---- hall screens --------------------------------------------------------
class Show(BaseModel):
    on: bool = True
    seconds: int = Field(ge=3, le=120)


class DisplayIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str = Field(min_length=2, max_length=100)
    events: Show = Show(seconds=10)
    offers: Show = Show(seconds=8)
    notices: Show = Show(seconds=8)
    sponsors: Show = Show(seconds=6)
    joined: Show = Show(on=False, seconds=8)  # new members
    birthdays: Show = Show(on=False, seconds=8)
    weddings: Show = Show(on=False, seconds=8)
    joined_from: date | None = None  # empty: since the first day of last month
    joined_to: date | None = None
    wish_days: Literal["today", "week", "month", "dates"] = "today"
    wish_from: date | None = None  # for "dates"
    wish_to: date | None = None
    wish_start: date | None = None  # nothing before this day
    venue: bool = True  # time and venue on event slides
    picture: bool = True
    sponsor: bool = True  # sponsor name on offer slides
    look: Literal["green", "night", "maroon", "gold", "light", "picture"] = "green"
    shade: int = Field(45, ge=0, le=80)  # how dark the background picture is made, so the words stay readable
    layout: Literal["auto", "wide", "tall", "custom"] = "auto"
    width: int = Field(1920, ge=200, le=8000)
    height: int = Field(1080, ge=200, le=8000)
    turn: Literal[0, 90, 270] = 0  # for a TV that hangs on its side


def _check_days(body: DisplayIn):
    if body.wish_days == "dates" and (not body.wish_from or not body.wish_to or body.wish_to < body.wish_from):
        raise HTTPException(422, "Choose the first and the last date of the birthdays and anniversaries")
    if body.joined_from and body.joined_to and body.joined_to < body.joined_from:
        raise HTTPException(422, "Check the joining dates")


def _greeted(s: Session, c: dict) -> dict[str, list]:
    """Who is on the screen now, for each kind of wish that is on."""
    day, get = today(), lambda k: date.fromisoformat(c[k]) if c.get(k) else None
    out = {}
    if c["joined"]["on"]:
        out["joined"] = wishes.joined(s, get("joined_from") or (day.replace(day=1) - timedelta(days=1)).replace(day=1), get("joined_to"))
    if not get("wish_start") or get("wish_start") <= day:
        on = wishes.days(c["wish_days"], day, get("wish_from"), get("wish_to"))
        for part, what in (("birthdays", "birthday"), ("weddings", "wedding")):
            if c[part]["on"]:
                out[part] = wishes.find(s, what, on)
    return out


def has_picture(s: Session, id: int) -> bool:
    return s.scalar(select(m.Picture.owner_id).where(m.Picture.kind == "screen", m.Picture.owner_id == id)) is not None


def _display(s: Session, d: m.Display) -> dict:
    return {"id": d.id, "name": d.name, "config": {**DisplayIn(name=d.name).model_dump(exclude={"name"}), **d.config}, "background": f"/public/pictures/screen/{d.id}" if has_picture(s, d.id) else None, "url": f"/static/slides.html#{d.key}", "online": bool(d.seen and time.time() - d.seen < 300), "seen": d.seen}


@router.get("/displays")
def displays(user: m.User = Depends(MANAGE), s: Session = Depends(get_db)):
    return [_display(s, d) for d in s.scalars(select(m.Display).order_by(m.Display.id))]


@router.post("/displays", status_code=201)
def add_display(body: DisplayIn, user: m.User = Depends(MANAGE), s: Session = Depends(get_db)):
    _check_days(body)
    d = m.Display(name=body.name, key=secrets.token_urlsafe(18), config=body.model_dump(mode="json", exclude={"name"}))
    s.add(d)
    s.flush()
    audit(s, user.username, "display", d.id, "add", after={"name": d.name})
    s.commit()
    return _display(s, d)


@router.put("/displays/{display_id}")
def edit_display(display_id: int, body: DisplayIn, user: m.User = Depends(MANAGE), s: Session = Depends(get_db)):
    d = s.get(m.Display, display_id)
    if d is None:
        raise HTTPException(404, "No such screen")
    _check_days(body)
    d.name, d.config = body.name, body.model_dump(mode="json", exclude={"name"})
    audit(s, user.username, "display", d.id, "edit", after=body.model_dump(mode="json"))
    s.commit()
    return _display(s, d)


@router.post("/displays/{display_id}/remove")
def remove_display(display_id: int, user: m.User = Depends(MANAGE), s: Session = Depends(get_db)):
    d = s.get(m.Display, display_id)
    if d:
        audit(s, user.username, "display", d.id, "remove", before={"name": d.name})
        s.execute(delete(m.Picture).where(m.Picture.kind == "screen", m.Picture.owner_id == d.id))
        s.delete(d)
        s.commit()
    return {"ok": True}


@router.put("/displays/{display_id}/background")
def background(display_id: int, body: Upload, user: m.User = Depends(MANAGE), s: Session = Depends(get_db)):
    if s.get(m.Display, display_id) is None:
        raise HTTPException(404, "No such screen")
    save_picture(s, "screen", display_id, body)
    audit(s, user.username, "display", display_id, "background")
    s.commit()
    return {"ok": True}


@router.get("/public/slides/{key}")
def slides(key: str, s: Session = Depends(get_db)):
    """Public events, running offers, notices and sponsors, and the wishes the admin switched on: only name and photo, never an age."""
    d = s.scalar(select(m.Display).where(m.Display.key == key))
    if d is None:
        raise HTTPException(404, "This screen was removed")
    d.seen, day, c, out = int(time.time()), today(), _display(s, d)["config"], []
    add = lambda part, **x: out.append({"kind": part, "seconds": c[part]["seconds"], **x})
    if c["events"]["on"]:
        have = _pictures(s, "event")
        for e in s.scalars(select(m.Event).where(m.Event.public, m.Event.cancelled.is_(False), m.Event.end_day >= day).order_by(m.Event.day, m.Event.starts).limit(12)):
            add("events", title=e.name, day=e.day, end_day=e.end_day, time=e.starts if c["venue"] else None, venue=e.venue if c["venue"] else None, text=e.note,
                picture=f"/public/pictures/event/{e.id}" if c["picture"] and e.id in have else None)
    if c["offers"]["on"]:
        have = _pictures(s, "offer")
        for o, p in running(s):
            add("offers", title=o.title, label=KINDS[o.kind], sponsor=p.name if c["sponsor"] else None, text=o.terms, note=limits(o) if o.limit_count or o.total_limit else None, until=o.end_date,
                picture=f"/public/pictures/offer/{o.id}" if c["picture"] and o.id in have else None)
    if c["notices"]["on"]:
        for n in notices_now(s):
            add("notices", title=n["title"], text=n["body"], picture=n["picture"] if c["picture"] else None)
    if c["sponsors"]["on"]:
        have = _pictures(s, "party")
        for p in _sponsors(s):
            add("sponsors", title=p.name, picture=f"/public/pictures/party/{p.id}" if p.id in have else None)
    for part, rows in _greeted(s, c).items():
        slots = ("family", "member") if part == "weddings" else ("member",)
        ids = [p.id for p, _ in rows]
        have = set(s.execute(select(m.Photo.member_id, m.Photo.slot).where(m.Photo.member_id.in_(ids), m.Photo.slot.in_(slots))).all()) if ids else set()
        size = 1 if len(rows) <= 12 else 8  # a long list goes in groups, so it does not take the whole day
        for i in range(0, len(rows), size):
            people = []
            for p, on in rows[i:i + size]:
                slot = next((x for x in slots if (p.id, x) in have), None)
                people.append({"name": p.name, "day": on, "picture": f"/public/slides/{key}/photo/{p.id}/{slot}" if slot else None})
            add(part, title=WISH[part], people=people)
    s.commit()
    design = _display(s, d)
    return {"name": d.name, "slides": out, "background": f"{design['background']}?v={s.scalar(select(func.length(m.Picture.data)).where(m.Picture.kind == 'screen', m.Picture.owner_id == d.id))}" if design["background"] and design["config"]["look"] == "picture" else None,
            **{k: design["config"][k] for k in ("look", "shade", "layout", "width", "height", "turn")}}


@router.get("/public/slides/{key}/photo/{member_id}/{slot}")
def slide_photo(key: str, member_id: int, slot: Literal["member", "family"], s: Session = Depends(get_db)):
    """The photo of someone who is on this screen now. For anybody else there is nothing here."""
    d = s.scalar(select(m.Display).where(m.Display.key == key))
    if d is None or not any(p.id == member_id for part, rows in _greeted(s, _display(s, d)["config"]).items() if part == "weddings" or slot == "member" for p, _ in rows):
        raise HTTPException(404, "No picture")
    row = s.get(m.Photo, (member_id, slot))
    if row is None:
        raise HTTPException(404, "No picture")
    return Response(row.data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=600"})


@router.get("/displays/sponsors")
def sponsors(user: m.User = Depends(MANAGE), s: Session = Depends(get_db)):
    have = _pictures(s, "party")
    return [{"id": p.id, "name": p.name, "picture": f"/public/pictures/party/{p.id}" if p.id in have else None} for p in _sponsors(s)]


def _sponsors(s: Session):
    """Everyone with a recurring charge that is running today, such as a signboard."""
    day = today()
    running_now = select(m.Contract.party_id).where(m.Contract.active, m.Contract.start_date <= day, or_(m.Contract.end_date.is_(None), m.Contract.end_date >= day))
    return s.scalars(select(m.Party).where(m.Party.id.in_(running_now)).order_by(m.Party.name))


# ---- ExCom review --------------------------------------------------------
@router.get("/review/{member_number}")
def review(member_number: str, cpr: bool = False, user: m.User = Depends(require("review.show")), s: Session = Depends(get_db)):
    x = get_member(s, member_number)
    due = outstanding(s, x, today())
    s.commit()
    return {"name": x.name, "number": x.member_number, "joined": x.date_joined, "status": x.status, "photo": data_url(s, x.id, "member"), "education": x.education, "profession": x.profession,
            "designation": x.designation, "company": x.company_name, "proposed_by": x.proposed_by, "seconded_by": x.seconded_by, "district": x.kerala_district, "interests": (x.extra or {}).get("interests"),
            "cpr": x.cpr if cpr else None, "total_due": f"{due['total']:.3f}",
            "subscriptions": [{"name": y.label, "paid_up_to": paid_up_to(y), "due": f"{due['by_subscription'][y.key]:.3f}"} for y in x.subscriptions],
            "family": [{"name": f.name, "relation": f.relation, "photo": data_url(s, x.id, f"f{f.id}")}
                       for f in s.scalars(select(m.FamilyMember).where(m.FamilyMember.member_id == x.id, m.FamilyMember.active).order_by(m.FamilyMember.id))]}


# ---- Padasala link -------------------------------------------------------
def _desk(s: Session, lock: bool = False) -> m.Desk:
    q = select(m.Desk).where(m.Desk.active, func.lower(m.Desk.name).like("%padasala%")).order_by(m.Desk.id).limit(1)
    d = s.scalar(q.with_for_update() if lock else q)
    if d is None:
        raise HTTPException(409, "There is no desk named Padasala. Add it in Lists and forms.")
    return d


def find_parent(s: Session, q: str) -> list[dict]:
    """Exact matches only, so the link cannot be used to read the member list."""
    q = q.strip()
    digits = "".join(c for c in q if c.isdigit())
    cond = [m.Member.member_number == q, m.Member.cpr == q]
    if len(digits) >= 8:
        cond += [m.Member.mobile.like("%" + digits[-8:]), m.Member.whatsapp.like("%" + digits[-8:])]
    spouse = select(m.FamilyMember.member_id).where(m.FamilyMember.active, or_(m.FamilyMember.cpr == q, *([m.FamilyMember.mobile.like("%" + digits[-8:])] if len(digits) >= 8 else [])))
    rows = s.scalars(select(m.Member).where(or_(*cond, m.Member.id.in_(spouse))).limit(5)).all() if len(q) >= 3 else []
    return [{"member_number": x.member_number, "name": x.name, "active": x.status == "active",
             "children": s.scalars(select(m.FamilyMember.name).where(m.FamilyMember.member_id == x.id, m.FamilyMember.active, m.FamilyMember.relation == "child").order_by(m.FamilyMember.id)).all()} for x in rows]


def _summary(s: Session) -> dict:
    d = _desk(s)
    month = s.scalar(select(func.sum(m.Payment.amount)).where(m.Payment.kind == "desk", m.Payment.desk_id == d.id, m.Payment.paid_on >= today().replace(day=1)))
    return {"desk": d.name, "month": f"{money(month or 0):.3f}", "unsettled": f"{sum(unsettled(s).get(d.id, {}).values(), ZERO):.3f}"}


@router.get("/padasala")
def padasala(q: str = "", user: m.User = Depends(require("padasala.view")), s: Session = Depends(get_db)):
    return {**_summary(s), "linked": s.get(m.Setting, "padasala_key") is not None, "parents": find_parent(s, q) if q else None}


@router.post("/padasala/key")
def padasala_key(user: m.User = Depends(require("users.manage")), s: Session = Depends(get_db)):
    """Shown once. A new key stops the old one."""
    key = secrets.token_urlsafe(32)
    s.merge(m.Setting(key="padasala_key", value=hashlib.sha256(key.encode()).hexdigest()))
    audit(s, user.username, "system", 0, "padasala_key")
    s.commit()
    return {"key": key}


def linked(request: Request, s: Session = Depends(get_db)) -> Session:
    row = s.get(m.Setting, "padasala_key")
    if row is None or not secrets.compare_digest(hashlib.sha256(request.headers.get("x-link-key", "").encode()).hexdigest(), row.value):
        raise HTTPException(401, "Wrong link key")
    return s


@router.get("/link/padasala/parent")
def link_parent(q: str, s: Session = Depends(linked)):
    return find_parent(s, q)


@router.get("/link/padasala/summary")
def link_summary(s: Session = Depends(linked)):
    return _summary(s)


class Collected(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    uid: str = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9._-]+$")  # the Padasala receipt number: the same one is never counted twice
    name: str = Field(min_length=2, max_length=200)
    amount: Decimal = Field(gt=0, le=100000, decimal_places=3)
    method: str = "cash"
    service: str = Field("Padasala", min_length=2, max_length=200)
    month: str | None = Field(None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$")  # the month the fee is for


@router.post("/link/padasala/collections")
def link_collection(body: Collected, s: Session = Depends(linked)):
    if body.method not in METHODS:
        raise HTTPException(422, "Unknown payment method")
    d, ref = _desk(s, lock=True), "padasala:" + body.uid
    old = s.scalar(select(m.Payment).where(m.Payment.reference == ref, m.Payment.reverses_id.is_(None)))
    if old:
        if old.amount != money(body.amount):
            raise HTTPException(409, "This receipt was already reported with another amount")
        return {"receipt_no": old.receipt_no, "already": True}
    p = m.Payment(kind="desk", desk_id=d.id, payer_name=body.name, about=body.service + (f" ({date.fromisoformat(body.month + '-01'):%B %Y})" if body.month else ""),
                  details={"lines": [{"name": body.service, "quantity": 1, "full": f"{body.amount:.3f}", "discount": "0.000", "amount": f"{body.amount:.3f}"}], "month": body.month}, amount=body.amount, method=body.method, paid_on=today(), reference=ref,
                  receipt_no=next_number(s, m.Payment.receipt_no, "DSK", today()), created_by="padasala")
    s.add(p)
    s.flush()
    audit(s, "padasala", "payment", p.id, "desk_receive", after={"amount": str(p.amount)})
    s.commit()
    return {"receipt_no": p.receipt_no, "already": False}
