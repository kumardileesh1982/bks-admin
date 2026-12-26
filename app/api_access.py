"""Access control: who may enter, gates and cameras, the entry log and member card QR."""
import base64
import hashlib
import io
import re
import secrets
import time
import zipfile
from datetime import date, datetime, time as clock, timedelta, timezone
from io import BytesIO
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

import segno
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from openpyxl import Workbook
from openpyxl.utils import get_column_letter
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from . import models as m
from .access_rules import CARD_MAX, MODES, clean_plate, everyone, gate_list, grace_days, person_stop, person_verdict, registered, split_plates
from .api_family import new_code
from .api_photos import data_url
from .api_members import get_member, today
from .auth import require, require_any
from .deps import get_db
from .groups import all_groups, of, vip_id
from .services import apply_expired_holds, audit

router = APIRouter()
BAHRAIN = ZoneInfo("Asia/Bahrain")
ONLINE_SECONDS = 300
GATEWAY = Path(__file__).resolve().parent / "gateway"


def _qr(text: str) -> Response:
    out = io.BytesIO()
    segno.make_qr(text).save(out, kind="svg", scale=8, omitsize=True)
    return Response(out.getvalue(), media_type="image/svg+xml")


def _person(p: dict) -> dict:
    v, o = p["verdict"], p["manual"]
    return {"key": p["id"], "member_number": p["member_number"], "number": p["number"], "family_id": p["family_id"], "name": p["name"], "relation": p["relation"], "status": p["status"],
            "paid_up_to": p["paid_up_to"], "plates": p["plates"], "allowed": v.allowed, "reason": v.reason, "until": v.until, "manual": v.manual,
            "manual_reason": o.reason if v.manual and o else None, "vip": p["vip"], "groups": p["groups"],
            "code": p["code"] if p["code"] and len(p["code"]) <= CARD_MAX else None, "chip": p["chip"],
            "card": "none" if not p["code"] else "ok" if len(p["code"]) <= CARD_MAX else "old"}


def _device(d: m.AccessDevice) -> dict:
    now = int(time.time())
    return {"id": d.id, "name": d.name, "kind": d.kind, "host": d.host, "door_no": d.door_no, "direction": d.direction, "practice": d.practice,
            "online": d.practice or bool(d.last_seen and now - d.last_seen < ONLINE_SECONDS and not d.last_error),
            "last_seen": d.last_seen, "error": d.last_error, "synced": d.synced, "mode": d.mode, "event_id": d.event_id, "groups": d.groups or []}


@router.get("/access")
def overview(totals: bool = False, user: m.User = Depends(require("access.view")), s: Session = Depends(get_db)):
    apply_expired_holds(s, today())
    s.commit()
    people = everyone(s, today()) if totals else []  # reading everyone is only for the Totals button
    count = lambda rows: {"allowed": sum(p["verdict"].allowed for p in rows), "blocked": sum(not p["verdict"].allowed for p in rows)}
    seen = s.get(m.Setting, "gateway_seen")
    return {"totals": totals, "grace_days": grace_days(s), "members": count([p for p in people if p["relation"] == "member"]),
            "family": count([p for p in people if p["relation"] != "member"]), "manual": sum(p["verdict"].manual for p in people),
            "vehicles": len({x for p in people for x in p["plates"]}),
            "cards_to_prepare": sum(1 for p in people if p["status"] == "active" and (not p["code"] or len(p["code"]) > CARD_MAX)),
            "devices": [_device(d) for d in s.scalars(select(m.AccessDevice).where(m.AccessDevice.active).order_by(m.AccessDevice.id))],
            "gateway": {"ready": s.get(m.Setting, "gateway_key") is not None, "seen": int(seen.value) if seen else None}}


@router.get("/access/people")
def people(q: str = "", state: Literal["all", "allowed", "blocked", "manual", "vip"] = "all", vehicles: bool = False,
           user: m.User = Depends(require("access.view")), s: Session = Depends(get_db)):
    q, plate = q.strip().lower(), clean_plate(q)
    only = None
    if state == "manual":
        only = [*s.scalars(select(m.AccessOverride.member_id)), *s.scalars(select(m.FamilyMember.member_id).join(m.FamilyOverride, m.FamilyOverride.family_id == m.FamilyMember.id))]
    elif state == "vip":
        only = s.scalars(select(m.Member.id).where(m.Member.vip)).all()
    elif q and not vehicles:
        only = s.scalars(select(m.Member.id).where(or_(m.Member.name.ilike(f"%{q}%"), m.Member.member_number.like(f"{q}%"), m.Member.member_number == q[:-1] + "0", m.Member.id.in_(select(m.FamilyMember.member_id).where(m.FamilyMember.name.ilike(f"%{q}%")))))
                         .order_by(m.Member.name).limit(200)).all()
    rows = []
    for p in everyone(s, today(), only=only):
        v = p["verdict"]
        if vehicles and not p["plates"] or state == "manual" and not v.manual or state in ("allowed", "blocked") and v.allowed != (state == "allowed"):
            continue
        if q and not (q in p["name"].lower() or p["member_number"].startswith(q) or (p["number"] or "").startswith(q) or plate and any(plate in x for x in p["plates"])):
            continue
        rows.append(p)
    return {"total": len(rows), "rows": [_person(p) for p in rows[:100]]}


@router.get("/members/{member_number}/access")
def member_access(member_number: str, user: m.User = Depends(require("access.view")), s: Session = Depends(get_db)):
    return [_person(p) for p in everyone(s, today(), get_member(s, member_number).id)]


class Grace(BaseModel):
    days: int = Field(ge=0, le=365)


@router.put("/access/grace")
def set_grace(body: Grace, user: m.User = Depends(require("access.manage")), s: Session = Depends(get_db)):
    before = grace_days(s)
    s.merge(m.Setting(key="grace_days", value=str(body.days)))
    audit(s, user.username, "system", 0, "grace_days", before={"days": before}, after={"days": body.days})
    s.commit()
    return {"grace_days": body.days}


class Who(BaseModel):
    member_number: str
    family_id: int | None = None


class Override(Who):
    allow: bool
    until: date
    reason: str = Field(min_length=3, max_length=300)


def _target(s: Session, body: Who):
    """The member, and the override table and key for the member or the family member."""
    member = get_member(s, body.member_number)
    if body.family_id is None:
        return member, m.AccessOverride, {"member_id": member.id}
    f = s.get(m.FamilyMember, body.family_id)
    if f is None or f.member_id != member.id or not f.active:
        raise HTTPException(404, "No such family member")
    return member, m.FamilyOverride, {"family_id": f.id}


@router.post("/access/override")
def override(body: Override, user: m.User = Depends(require("access.manage")), s: Session = Depends(get_db)):
    if body.until < today():
        raise HTTPException(422, "The end date has already passed")
    member, table, key = _target(s, body)
    if body.allow and member.status != "active":
        raise HTTPException(409, "This member is not active. Change the member status first.")
    s.merge(table(**key, allow=body.allow, until=body.until, reason=body.reason.strip()))
    audit(s, user.username, "member", member.id, "access_override",
          after={**key, "allow": body.allow, "until": str(body.until), "reason": body.reason})
    s.commit()
    return {"ok": True}


@router.post("/access/override/clear")
def clear_override(body: Who, user: m.User = Depends(require("access.manage")), s: Session = Depends(get_db)):
    member, table, key = _target(s, body)
    row = s.get(table, next(iter(key.values())))
    if row:
        audit(s, user.username, "member", member.id, "access_override_end", before={**key, "allow": row.allow, "until": str(row.until)})
        s.delete(row)
        s.commit()
    return {"ok": True}


class Vip(BaseModel):
    member_number: str
    vip: bool


@router.put("/access/vip")
def set_vip(body: Vip, user: m.User = Depends(require("access.manage")), s: Session = Depends(get_db)):
    """A VIP member and the family may enter when a place is set to VIP only."""
    member = get_member(s, body.member_number)
    audit(s, user.username, "member", member.id, "vip", before={"vip": member.vip}, after={"vip": body.vip})
    member.vip = body.vip
    s.commit()
    return {"ok": True}


# ---- cards ---------------------------------------------------------------
@router.get("/members/{member_number}/card.svg")
def card(member_number: str, user: m.User = Depends(require("members.edit")), s: Session = Depends(get_db)):
    member = get_member(s, member_number)
    row = s.get(m.MemberCard, member.id)
    if row is None:
        row = m.MemberCard(member_id=member.id, code=new_code("M"))
        s.add(row)
        audit(s, user.username, "member", member.id, "card_issued")
        s.commit()
    return _qr(row.code)


@router.post("/access/cards/replace")
def replace_card(body: Who, user: m.User = Depends(require("members.edit")), s: Session = Depends(get_db)):
    """A lost card: the old QR stops working at once on the screens, and at the gates on the next update."""
    member, _, key = _target(s, body)
    if body.family_id is None:
        s.merge(m.MemberCard(member_id=member.id, code=new_code("M"), printed_on=None, chip=None))
    else:
        f = s.get(m.FamilyMember, body.family_id)
        f.code, f.printed_on, f.chip = new_code("F"), None, None
    audit(s, user.username, "member", member.id, "card_replaced", after=key)
    s.commit()
    return {"ok": True}


@router.post("/access/cards/prepare")
def prepare_cards(user: m.User = Depends(require("access.manage")), s: Session = Depends(get_db)):
    """Give a card to every active member without one, and renew old QR codes that are too long for the door readers."""
    made = renewed = 0
    rows = {c.member_id: c for c in s.scalars(select(m.MemberCard))}
    active = set(s.scalars(select(m.Member.id).where(m.Member.status == "active")))
    for member_id in active:
        if member_id not in rows:
            s.add(m.MemberCard(member_id=member_id, code=new_code("M")))
            made += 1
        elif len(rows[member_id].code) > CARD_MAX:
            rows[member_id].code, rows[member_id].printed_on = new_code("M"), None
            renewed += 1
    for f in s.scalars(select(m.FamilyMember).where(m.FamilyMember.active, func.length(m.FamilyMember.code) > CARD_MAX)):
        if f.member_id in active:
            f.code, f.printed_on = new_code("F"), None
            renewed += 1
    audit(s, user.username, "system", 0, "prepare_cards", after={"made": made, "renewed": renewed})
    s.commit()
    return {"made": made, "renewed": renewed}


# ---- check at the gate ---------------------------------------------------
class Code(BaseModel):
    code: str = Field(min_length=1, max_length=60)
    device_id: int | None = None
    test: bool = False
    event_id: int | None = None  # the guard checks for one event


def _screen_mode(s: Session) -> tuple[str, int | None]:
    """The entry mode of the main entrance, for the gate check page."""
    row = s.get(m.Setting, "gate_mode")
    mode, _, event = (row.value if row else "members").partition(":")
    return mode, int(event) if event else None


def _screen_groups(s: Session) -> list[int]:
    row = s.get(m.Setting, "gate_groups")
    return [int(x) for x in row.value.split(",") if x] if row else []


def _events_now(s: Session, days: int = 0) -> list[dict]:
    q = select(m.Event).where(m.Event.cancelled.is_(False), m.Event.end_day >= today(), m.Event.day <= today() + timedelta(days=days)).order_by(m.Event.day, m.Event.starts)
    return [{"id": e.id, "name": e.name, "day": e.day, "end_day": e.end_day, "starts": e.starts, "ends": e.ends, "entry": e.entry, "mode_name": MODES.get(e.entry, "Open to everyone")} for e in s.scalars(q)]


@router.get("/access/modes")
def modes(user: m.User = Depends(require_any("access.view", "access.check")), s: Session = Depends(get_db)):
    mode, event_id = _screen_mode(s)
    return {"modes": [{"code": k, "name": v} for k, v in MODES.items()], "screen": {"mode": mode, "event_id": event_id, "groups": _screen_groups(s)}, "groups": [{"id": g.id, "name": g.name, "color": g.color} for g in all_groups(s)], "events": _events_now(s), "coming": _events_now(s, 60)}


class Mode(BaseModel):
    mode: Literal["members", "guests_members", "guests", "reg_members", "vip", "groups"]
    event_id: int | None = None
    groups: list[int] = Field([], max_length=30)
    device_id: int | None = None  # empty: the gate check page


@router.put("/access/mode")
def set_mode(body: Mode, user: m.User = Depends(require("access.manage")), s: Session = Depends(get_db)):
    if body.event_id and s.get(m.Event, body.event_id) is None:
        raise HTTPException(404, "Event not found")
    if body.mode == "groups" and not body.groups:
        raise HTTPException(422, "Tick at least one category")
    if not set(body.groups) <= {g.id for g in all_groups(s)}:
        raise HTTPException(422, "Unknown category")
    chosen = sorted(set(body.groups)) if body.mode == "groups" else []
    if body.device_id:
        d = _get_device(s, body.device_id)
        d.mode, d.event_id, d.groups = body.mode, body.event_id, chosen or None
    else:
        s.merge(m.Setting(key="gate_mode", value=body.mode + (f":{body.event_id}" if body.event_id else "")))
        s.merge(m.Setting(key="gate_groups", value=",".join(map(str, chosen))))
    audit(s, user.username, "access_device", body.device_id or 0, "mode", after=body.model_dump())
    s.commit()
    return {"ok": True}


def _by_mode(s: Session, mode: str, event_id: int | None, member_id: int | None, p: m.EventPass | None, groups: list[int] = ()) -> str | None:
    """Why the entry mode stops this person, or nothing when it does not."""
    if mode == "open" or mode == "guests_members" and not (p and event_id and p.event_id != event_id):
        return None
    if p and event_id and p.event_id != event_id:
        return "Pass is for another event"
    if mode == "groups":
        x, v = None if p else s.get(m.Member, member_id), vip_id(s)
        mine = {v} if p and p.vip else set(of(x.vip, x.groups, v)) if x else set()
        if x and not mine & set(groups) and v in groups and any(r.vip and r.member_id == member_id for r, _ in registered(s, today(), event_id)):
            return None
        return None if mine & set(groups) else "Not in the categories for this gate"
    if mode == "vip":
        vip = p.vip if p else s.get(m.Member, member_id).vip or any(x.vip and x.member_id == member_id for x, _ in registered(s, today(), event_id))
        return None if vip else "VIP only"
    if p:
        return "Members only" if mode == "members" else "Registered members only" if mode == "reg_members" and not p.member_id else None
    if mode == "members" or any(x.member_id == member_id for x, _ in registered(s, today(), event_id)):
        return None
    return "Not registered for this event"


def _use_pass(p: m.EventPass, event: m.Event, test: bool) -> tuple[bool, str]:
    if p.status != "issued":
        return False, "Pass cancelled"
    if event.cancelled:
        return False, "Event cancelled"
    if not event.day <= today() <= event.end_day:
        return False, "Pass is for another date"
    if p.used and not event.reentry:
        return False, "Pass already used"
    if not test:
        p.used = True
    return True, f"{event.name[:80]}: {p.persons} person(s)"


WHO = {"staff": "staff", "resident": "guest staying at BKS", "other": "added by the office"}


CHIP_OWNERS = (m.MemberCard, m.FamilyMember, m.AccessPerson)


def chip_owner(s: Session, number: str):
    """Who holds this chip. A reader may show the same number with or without the zeros in front."""
    if not number.isdigit() or len(number) < 7 or len(number) > 20:
        return None
    short = number.lstrip("0")
    forms = {number, short, short.zfill(8), short.zfill(10)}
    return next((x for t in CHIP_OWNERS if (x := s.scalar(select(t).where(t.chip.in_(forms)).limit(1)))), None)


def _by_chip(s: Session, code: str) -> str:
    x = chip_owner(s, code) if len(code) < 18 else None
    return x.code if x else code


def _extra(s: Session, x: m.AccessPerson, mode: str, groups: list[int]) -> tuple:
    v = person_verdict(x, today())
    stop = person_stop(x, mode, groups, vip_id(s)) if v.allowed else None
    return (f"{x.name} ({WHO[x.kind]})", v.allowed and not stop, stop or v.reason, x.end if v.allowed and not stop else None,
            "data:image/jpeg;base64," + base64.b64encode(x.photo).decode() if x.photo else None)


def _plate_person(s: Session, plate: str) -> m.AccessPerson | None:
    rows = [x for x in s.scalars(select(m.AccessPerson).where(m.AccessPerson.plates.is_not(None))) if plate in split_plates(x.plates)]
    return next((x for x in rows if person_verdict(x, today()).allowed), rows[0] if rows else None)


@router.post("/access/check")
def check(body: Code, user: m.User = Depends(require("access.check")), s: Session = Depends(get_db)):
    device = s.get(m.AccessDevice, body.device_id) if body.device_id else None
    code, plate = body.code.strip(), clean_plate(body.code)
    if device:
        mode, event_id, groups = device.mode, device.event_id, device.groups or []
    elif body.event_id:
        event = s.get(m.Event, body.event_id)
        mode, event_id = (event.entry, event.id) if event else ("guests_members", None)
        groups = []
    else:
        (mode, event_id), groups = _screen_mode(s), _screen_groups(s)
    apply_expired_holds(s, today())
    who, ok, reason, photo, member_id, until = "Unknown", False, "QR or number plate not known", None, None, None
    is_plate = False
    card_ = s.scalar(select(m.MemberCard).where(m.MemberCard.code == code))
    if not (device and device.kind == "anpr"):
        code = _by_chip(s, code)
        card_ = card_ or s.scalar(select(m.MemberCard).where(m.MemberCard.code == code))
    fam = None if card_ else s.scalar(select(m.FamilyMember).where(m.FamilyMember.code == code))
    p = None if card_ or fam else s.scalar(select(m.EventPass).where(m.EventPass.code == code).with_for_update())
    extra = None if card_ or fam or p else s.scalar(select(m.AccessPerson).where(m.AccessPerson.code == code))
    if card_ or fam:
        member_id = card_.member_id if card_ else fam.member_id
        row = next((x for x in everyone(s, today(), member_id) if x["family_id"] == (fam.id if fam else None)), None)
        photo = data_url(s, member_id, f"f{fam.id}" if fam else "member")
        if row is None:
            who, reason = fam.name, "Card cancelled"
        else:
            v = row["verdict"]
            who = f"{row['member_number']} {row['name']}" if card_ else f"{row['number'] or ''} {row['name']} ({row['relation']} of {row['member_number']})".strip()
            ok, reason, until = v.allowed, v.reason, v.until
            stop = ok and _by_mode(s, mode, event_id, member_id, None, groups)
            if stop:
                ok, reason, until = False, stop, None
    elif p:
        stop = _by_mode(s, mode, event_id, None, p, groups)
        if stop == "Members only" and not device and not body.event_id:
            stop = "This is an event pass. Choose the event on this page first"
        who, (ok, reason) = p.name, (False, stop) if stop else _use_pass(p, s.get(m.Event, p.event_id), body.test)
    elif extra:
        who, ok, reason, until, photo = _extra(s, extra, mode, groups)
    elif plate:
        owners = [x for x in everyone(s, today()) if plate in x["plates"]]
        if owners:
            is_plate = True
            best = next((x for x in owners if x["verdict"].allowed), owners[0])
            member_id, who = best["member_id"], f"{best['member_number']} {best['name']}"
            ok, reason, until = best["verdict"].allowed, best["verdict"].reason, best["verdict"].until
            photo = data_url(s, member_id, "member")
            stop = ok and _by_mode(s, mode, event_id, member_id, None, groups)
            if stop:
                ok, reason, until = False, stop, None
        if not ok and (extra := _plate_person(s, plate)):  # a vehicle of staff or of a guest
            other = _extra(s, extra, mode, groups)
            if other[1] or not owners:
                is_plate, member_id = True, None
                who, ok, reason, until, photo = other
        if device and device.kind == "anpr":
            is_plate = True
    s.add(m.AccessLog(who=who[:200], allowed=ok, reason=reason[:100], source="test" if body.test else "screen", member_id=member_id,
                      device_id=device.id if device else None, plate=plate if is_plate else None))
    s.commit()
    return {"who": who, "allowed": ok, "reason": reason, "photo": photo, "until": until}


# ---- entry log -----------------------------------------------------------
def _utc(at: datetime) -> datetime:
    return at if at.tzinfo else at.replace(tzinfo=timezone.utc)


def _log_query(day_from: date | None, day_to: date | None, q: str, result: str, device_id: int | None):
    start = datetime.combine(day_from or today() - timedelta(days=6), clock.min, BAHRAIN).astimezone(timezone.utc)
    end = datetime.combine((day_to or today()) + timedelta(days=1), clock.min, BAHRAIN).astimezone(timezone.utc)
    stmt = select(m.AccessLog).where(m.AccessLog.at >= start, m.AccessLog.at < end)
    if q.strip():
        stmt = stmt.where(or_(m.AccessLog.who.ilike(f"%{q.strip()}%"), m.AccessLog.plate == clean_plate(q)))
    if result in ("allowed", "refused"):
        stmt = stmt.where(m.AccessLog.allowed.is_(result == "allowed"))
    if device_id:
        stmt = stmt.where(m.AccessLog.device_id == device_id)
    return stmt.order_by(m.AccessLog.at.desc(), m.AccessLog.id.desc())


@router.get("/access/log")
def log(day_from: date | None = None, day_to: date | None = None, q: str = "", result: str = "", device_id: int | None = None,
        user: m.User = Depends(require("access.view")), s: Session = Depends(get_db)):
    names = dict(s.execute(select(m.AccessDevice.id, m.AccessDevice.name)).all())
    return [{"at": _utc(x.at), "who": x.who, "allowed": x.allowed, "reason": x.reason, "source": x.source, "plate": x.plate,
             "device": names.get(x.device_id)} for x in s.scalars(_log_query(day_from, day_to, q, result, device_id).limit(200))]


@router.get("/access/log.xlsx")
def log_file(day_from: date | None = None, day_to: date | None = None, q: str = "", result: str = "", device_id: int | None = None,
             user: m.User = Depends(require("access.view")), s: Session = Depends(get_db)):
    names = dict(s.execute(select(m.AccessDevice.id, m.AccessDevice.name)).all())
    rows = [[_utc(x.at).astimezone(BAHRAIN).replace(tzinfo=None), x.who, "Allowed" if x.allowed else "Refused", x.reason, x.plate,
             names.get(x.device_id) or "Screen", x.source] for x in s.scalars(_log_query(day_from, day_to, q, result, device_id).limit(50000))]
    audit(s, user.username, "system", 0, "export_access_log", after={"rows": len(rows)})
    s.commit()
    return excel(["Time", "Who", "Result", "Reason", "Number plate", "Gate", "Source"], rows)


def excel(head: list[str], rows: list[list]) -> Response:
    wb = Workbook()
    ws = wb.active
    ws.append(head)
    ws.freeze_panes = "A2"
    for r in rows:
        ws.append(r)
        for i, v in enumerate(r, start=1):
            if isinstance(v, str) and v.startswith("="):
                ws.cell(ws.max_row, i).data_type = "s"  # text is never run as a formula
    for i, _ in enumerate(head, start=1):
        ws.column_dimensions[get_column_letter(i)].width = 22
    ws.auto_filter.ref = ws.dimensions
    out = BytesIO()
    wb.save(out)
    return Response(out.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


# ---- gates and cameras ---------------------------------------------------
class Device(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str = Field(min_length=2, max_length=100)
    kind: Literal["door", "anpr"]
    host: str = Field("", max_length=100)
    door_no: int = Field(1, ge=1, le=64)
    direction: Literal["in", "out"] = "in"
    practice: bool = False


def _check_device(body: Device):
    if not body.practice and not re.fullmatch(r"[A-Za-z0-9.-]+(:\d{1,5})?", body.host):
        raise HTTPException(422, "Enter the device address on the BKS network, for example 192.168.1.64")


@router.post("/access/devices", status_code=201)
def add_device(body: Device, user: m.User = Depends(require("access.manage")), s: Session = Depends(get_db)):
    _check_device(body)
    d = m.AccessDevice(**body.model_dump())
    s.add(d)
    s.flush()
    audit(s, user.username, "access_device", d.id, "add", after=body.model_dump())
    s.commit()
    return {"id": d.id}


def _get_device(s: Session, device_id: int) -> m.AccessDevice:
    d = s.get(m.AccessDevice, device_id)
    if d is None or not d.active:
        raise HTTPException(404, "No such gate or camera")
    return d


@router.put("/access/devices/{device_id}")
def edit_device(device_id: int, body: Device, user: m.User = Depends(require("access.manage")), s: Session = Depends(get_db)):
    _check_device(body)
    d = _get_device(s, device_id)
    before = {k: getattr(d, k) for k in body.model_dump()}
    for k, v in body.model_dump().items():
        setattr(d, k, v)
    audit(s, user.username, "access_device", d.id, "edit", before=before, after=body.model_dump())
    s.commit()
    return {"ok": True}


@router.post("/access/devices/{device_id}/remove")
def remove_device(device_id: int, user: m.User = Depends(require("access.manage")), s: Session = Depends(get_db)):
    d = _get_device(s, device_id)
    d.active = False
    audit(s, user.username, "access_device", d.id, "remove", before={"name": d.name})
    s.commit()
    return {"ok": True}


class Open(BaseModel):
    reason: str = Field(min_length=3, max_length=100)


@router.post("/access/devices/{device_id}/open")
def open_gate(device_id: int, body: Open, user: m.User = Depends(require("access.manage")), s: Session = Depends(get_db)):
    d = _get_device(s, device_id)
    c = m.GateCommand(device_id=d.id, who=user.username, reason=body.reason.strip(), created=int(time.time()),
                      result="Opened (practice)" if d.practice else None)
    s.add(c)
    s.flush()
    if d.practice:
        s.add(m.AccessLog(who=f"Opened by {user.username}", allowed=True, reason=c.reason, source="manual", device_id=d.id))
    audit(s, user.username, "access_device", d.id, "open", after={"reason": c.reason})
    s.commit()
    return {"id": c.id, "result": c.result}


@router.get("/access/commands/{command_id}")
def command(command_id: int, user: m.User = Depends(require("access.manage")), s: Session = Depends(get_db)):
    c = s.get(m.GateCommand, command_id)
    if c is None:
        raise HTTPException(404, "Not found")
    expired = c.result is None and time.time() - c.created > COMMAND_SECONDS
    return {"result": "Not opened: the gateway PC did not answer" if expired else c.result}


# ---- gateway PC ----------------------------------------------------------
COMMAND_SECONDS = 30  # an "open now" that is not picked up in this time is dropped, never opened late


@router.post("/access/gateway.zip")
def gateway_zip(request: Request, user: m.User = Depends(require("users.manage")), s: Session = Depends(get_db)):
    """The program for the BKS PC, with a new key. The old key stops working."""
    key = secrets.token_urlsafe(32)
    s.merge(m.Setting(key="gateway_key", value=hashlib.sha256(key.encode()).hexdigest()))
    audit(s, user.username, "system", 0, "gateway_key")
    scheme = request.headers.get("x-forwarded-proto", request.url.scheme)
    devices = s.scalars(select(m.AccessDevice).where(m.AccessDevice.active, m.AccessDevice.practice.is_(False)).order_by(m.AccessDevice.id)).all()
    config = f"[server]\nurl = {scheme}://{request.url.netloc}\nkey = {key}\n"
    for d in devices:
        config += f"\n# {re.sub(r'[^A-Za-z0-9 .-]', ' ', d.name)} ({d.host})\n[device {d.id}]\nusername = admin\npassword = \n"
    out = BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(GATEWAY.iterdir()):
            if f.is_file():
                z.writestr("bks-gateway/" + f.name, f.read_bytes())
        z.writestr("bks-gateway/config.ini", config)
    s.commit()
    return Response(out.getvalue(), media_type="application/zip")


def gateway(request: Request, s: Session = Depends(get_db)) -> Session:
    row = s.get(m.Setting, "gateway_key")
    given = hashlib.sha256(request.headers.get("x-gateway-key", "").encode()).hexdigest()
    if row is None or not secrets.compare_digest(given, row.value):
        raise HTTPException(401, "Wrong gateway key")
    s.merge(m.Setting(key="gateway_seen", value=str(int(time.time()))))
    return s


@router.get("/gateway/plan")
def plan(s: Session = Depends(gateway)):
    apply_expired_holds(s, today())
    rows, day, held, devices, people_ = everyone(s, today()), today(), {}, [], {}
    for d in s.scalars(select(m.AccessDevice).where(m.AccessDevice.active, m.AccessDevice.practice.is_(False)).order_by(m.AccessDevice.id)):
        key = (d.mode, d.event_id, tuple(d.groups or []))
        if key not in held:
            held[key] = gate_list(s, day, d.mode, d.event_id, rows=rows, groups=d.groups)
        for p in held[key][0]:
            people_.setdefault((p["id"], p["end"]), {**p, "devices": []})["devices"].append(d.id)
        devices.append({"id": d.id, "name": d.name, "kind": d.kind, "host": d.host, "door_no": d.door_no, "direction": d.direction, **({"plates": held[key][1]} if d.kind == "anpr" else {})})
    s.commit()
    return {"day": day, "devices": devices, "people": list(people_.values()), "plates": {}}


@router.get("/gateway/commands")
def commands(s: Session = Depends(gateway)):
    rows = s.scalars(select(m.GateCommand).where(m.GateCommand.result.is_(None), m.GateCommand.created >= int(time.time()) - COMMAND_SECONDS)).all()
    s.commit()
    return [{"id": c.id, "device_id": c.device_id} for c in rows]


class DeviceState(BaseModel):
    id: int
    error: str | None = None
    synced: int | None = None


class Entry(BaseModel):
    uid: str = Field(max_length=80)
    device_id: int
    at: datetime
    person: str | None = None  # M12, F3, E9 or S4
    card: str | None = None
    plate: str | None = None
    allowed: bool
    note: str = ""


class Done(BaseModel):
    id: int
    result: str


class Report(BaseModel):
    devices: list[DeviceState] = []
    entries: list[Entry] = Field([], max_length=500)
    done: list[Done] = []


@router.post("/gateway/report")
def report(body: Report, s: Session = Depends(gateway)):
    now = int(time.time())
    for x in body.devices:
        d = s.get(m.AccessDevice, x.id)
        if d:
            d.last_error = (x.error or "")[:300] or None
            d.synced = x.synced if x.synced is not None else d.synced
            if not x.error:
                d.last_seen = now
    for x in body.done:
        c = s.get(m.GateCommand, x.id)
        if c and c.result is None:
            c.result = x.result[:200]
            s.add(m.AccessLog(who=f"Opened by {c.who}" if x.result == "Opened" else f"{c.who}: gate not opened", allowed=x.result == "Opened",
                              reason=(c.reason if x.result == "Opened" else x.result)[:100], source="manual", device_id=c.device_id))
    uids = [x.uid for x in body.entries]
    have = set(s.scalars(select(m.AccessLog.uid).where(m.AccessLog.uid.in_(uids)))) if uids else set()
    for x in body.entries:
        if x.uid in have:
            continue
        have.add(x.uid)
        who, member_id, plate = _entry_who(s, x)
        s.add(m.AccessLog(at=_utc(x.at), who=who[:200], allowed=x.allowed, reason=(x.note or ("OK" if x.allowed else "Refused by the device"))[:100],
                          source="device", device_id=x.device_id, member_id=member_id, plate=plate, uid=x.uid))
    s.commit()
    return {"ok": True}


def _entry_who(s: Session, x: Entry) -> tuple[str, int | None, str | None]:
    plate = clean_plate(x.plate) or None
    kind, number = (x.person or "")[:1], (x.person or "")[1:]
    if number.isdigit() and int(number) < 2 ** 31:
        if kind == "M" and (r := s.get(m.Member, int(number))):
            return f"{r.member_number} {r.name}", r.id, plate
        if kind == "F" and (f := s.get(m.FamilyMember, int(number))):
            return f"{f.name} ({f.relation} of {s.get(m.Member, f.member_id).member_number})", f.member_id, plate
        if kind == "E" and (p := s.get(m.EventPass, int(number))):
            if x.allowed:
                p.used = True
            return f"{p.name} (event pass)", None, plate
        if kind == "S" and (e := s.get(m.AccessPerson, int(number))):
            return f"{e.name} ({WHO[e.kind]})", None, plate
    if plate and (e := _plate_person(s, plate)):
        return f"{e.name} ({WHO[e.kind]})", None, plate
    return "Unknown" + (f" plate {plate}" if plate else f" card ending {x.card[-4:]}" if x.card else ""), None, plate
