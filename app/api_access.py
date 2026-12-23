"""Access control: who may enter, gates and cameras, the entry log, member card QR and event passes."""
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
from fastapi import APIRouter, Depends, File, HTTPException, Request, Response, UploadFile
from openpyxl import Workbook, load_workbook
from openpyxl.utils import get_column_letter
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from . import models as m
from .access_rules import CARD_MAX, clean_plate, everyone, gate_list, grace_days
from .api_family import new_code
from .api_photos import data_url
from .api_members import get_member, today
from .auth import require
from .deps import get_db
from .importer import _txt
from .services import apply_expired_holds, audit

router = APIRouter()
BAHRAIN = ZoneInfo("Asia/Bahrain")
ONLINE_SECONDS = 300
GATEWAY = Path(__file__).resolve().parent / "gateway"


def _qr(text: str) -> Response:
    out = io.BytesIO()
    segno.make(text).save(out, kind="svg", scale=8)
    return Response(out.getvalue(), media_type="image/svg+xml")


def _person(p: dict) -> dict:
    v, o = p["verdict"], p["manual"]
    return {"member_number": p["member_number"], "family_id": p["family_id"], "name": p["name"], "relation": p["relation"], "status": p["status"],
            "paid_up_to": p["paid_up_to"], "plates": p["plates"], "allowed": v.allowed, "reason": v.reason, "until": v.until, "manual": v.manual,
            "manual_reason": o.reason if v.manual and o else None,
            "card": "none" if not p["code"] else "ok" if len(p["code"]) <= CARD_MAX else "old"}


def _device(d: m.AccessDevice) -> dict:
    now = int(time.time())
    return {"id": d.id, "name": d.name, "kind": d.kind, "host": d.host, "door_no": d.door_no, "direction": d.direction, "practice": d.practice,
            "online": d.practice or bool(d.last_seen and now - d.last_seen < ONLINE_SECONDS and not d.last_error),
            "last_seen": d.last_seen, "error": d.last_error, "synced": d.synced}


@router.get("/access")
def overview(user: m.User = Depends(require("access.view")), s: Session = Depends(get_db)):
    apply_expired_holds(s, today())
    s.commit()
    people = everyone(s, today())
    count = lambda rows: {"allowed": sum(p["verdict"].allowed for p in rows), "blocked": sum(not p["verdict"].allowed for p in rows)}
    seen = s.get(m.Setting, "gateway_seen")
    return {"grace_days": grace_days(s), "members": count([p for p in people if p["relation"] == "member"]),
            "family": count([p for p in people if p["relation"] != "member"]), "manual": sum(p["verdict"].manual for p in people),
            "vehicles": len({x for p in people for x in p["plates"]}),
            "cards_to_prepare": sum(1 for p in people if p["status"] == "active" and (not p["code"] or len(p["code"]) > CARD_MAX)),
            "devices": [_device(d) for d in s.scalars(select(m.AccessDevice).where(m.AccessDevice.active).order_by(m.AccessDevice.id))],
            "gateway": {"ready": s.get(m.Setting, "gateway_key") is not None, "seen": int(seen.value) if seen else None}}


@router.get("/access/people")
def people(q: str = "", state: Literal["all", "allowed", "blocked", "manual"] = "all", vehicles: bool = False,
           user: m.User = Depends(require("access.view")), s: Session = Depends(get_db)):
    q, plate = q.strip().lower(), clean_plate(q)
    rows = []
    for p in everyone(s, today()):
        v = p["verdict"]
        if vehicles and not p["plates"] or state == "manual" and not v.manual or state in ("allowed", "blocked") and v.allowed != (state == "allowed"):
            continue
        if q and not (q in p["name"].lower() or p["member_number"].startswith(q) or plate and any(plate in x for x in p["plates"])):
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
        raise HTTPException(409, "This member is on hold or has left. Change the member status first.")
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
        s.merge(m.MemberCard(member_id=member.id, code=new_code("M")))
    else:
        s.get(m.FamilyMember, body.family_id).code = new_code("F")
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
            rows[member_id].code = new_code("M")
            renewed += 1
    for f in s.scalars(select(m.FamilyMember).where(m.FamilyMember.active, func.length(m.FamilyMember.code) > CARD_MAX)):
        if f.member_id in active:
            f.code = new_code("F")
            renewed += 1
    audit(s, user.username, "system", 0, "prepare_cards", after={"made": made, "renewed": renewed})
    s.commit()
    return {"made": made, "renewed": renewed}


# ---- check at the gate ---------------------------------------------------
class Code(BaseModel):
    code: str = Field(min_length=1, max_length=60)
    device_id: int | None = None
    test: bool = False


def _use_pass(p: m.EventPass, event: m.Event, test: bool) -> tuple[bool, str]:
    if p.status != "issued":
        return False, "Pass cancelled"
    if event.day != today():
        return False, "Pass is for another date"
    if p.used and not event.reentry:
        return False, "Pass already used"
    if not test:
        p.used = True
    return True, f"{event.name[:80]}: {p.persons} person(s)"


@router.post("/access/check")
def check(body: Code, user: m.User = Depends(require("access.check")), s: Session = Depends(get_db)):
    device = s.get(m.AccessDevice, body.device_id) if body.device_id else None
    code, plate = body.code.strip(), clean_plate(body.code)
    apply_expired_holds(s, today())
    who, ok, reason, photo, member_id, until = "Unknown", False, "QR or number plate not known", None, None, None
    is_plate = False
    card_ = s.scalar(select(m.MemberCard).where(m.MemberCard.code == code))
    fam = None if card_ else s.scalar(select(m.FamilyMember).where(m.FamilyMember.code == code))
    p = None if card_ or fam else s.scalar(select(m.EventPass).where(m.EventPass.code == code).with_for_update())
    if card_ or fam:
        member_id = card_.member_id if card_ else fam.member_id
        row = next((x for x in everyone(s, today(), member_id) if x["family_id"] == (fam.id if fam else None)), None)
        photo = data_url(s, member_id, f"f{fam.id}" if fam else "member")
        if row is None:
            who, reason = fam.name, "Card cancelled"
        else:
            v = row["verdict"]
            who = f"{row['member_number']} {row['name']}" if card_ else f"{row['name']} ({row['relation']} of {row['member_number']})"
            ok, reason, until = v.allowed, v.reason, v.until
    elif p:
        who, (ok, reason) = p.name, _use_pass(p, s.get(m.Event, p.event_id), body.test)
    elif plate:
        owners = [x for x in everyone(s, today()) if plate in x["plates"]]
        if owners:
            is_plate = True
            best = next((x for x in owners if x["verdict"].allowed), owners[0])
            member_id, who = best["member_id"], f"{best['member_number']} {best['name']}"
            ok, reason, until = best["verdict"].allowed, best["verdict"].reason, best["verdict"].until
            photo = data_url(s, member_id, "member")
        elif device and device.kind == "anpr":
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
    people_, plates = gate_list(s, today())
    devices = [{"id": d.id, "name": d.name, "kind": d.kind, "host": d.host, "door_no": d.door_no, "direction": d.direction}
               for d in s.scalars(select(m.AccessDevice).where(m.AccessDevice.active, m.AccessDevice.practice.is_(False)))]
    s.commit()
    return {"day": today(), "devices": devices, "people": people_, "plates": plates}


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
    person: str | None = None  # M12, F3 or E9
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
    return "Unknown" + (f" plate {plate}" if plate else f" card ending {x.card[-4:]}" if x.card else ""), None, plate


# ---- events and passes ---------------------------------------------------
class NewEvent(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    day: date
    pass_limit: int = Field(ge=1, le=10000)
    approve_all: bool = False
    reentry: bool = False


class Registration(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    mobile: str = Field(min_length=6, max_length=20)
    persons: int = Field(ge=1, le=20)


@router.get("/events")
def events(user: m.User = Depends(require("events.manage")), s: Session = Depends(get_db)):
    return [{"id": e.id, "name": e.name, "day": e.day, "pass_limit": e.pass_limit, "approve_all": e.approve_all,
             "passes": [{"id": p.id, "name": p.name, "mobile": p.mobile, "persons": p.persons, "status": p.status,
                         "code": p.code, "used": p.used}
                        for p in s.scalars(select(m.EventPass).where(m.EventPass.event_id == e.id).order_by(m.EventPass.id))]}
            for e in s.scalars(select(m.Event).order_by(m.Event.day.desc()).limit(20))]


@router.post("/events", status_code=201)
def add_event(body: NewEvent, user: m.User = Depends(require("events.manage")), s: Session = Depends(get_db)):
    e = m.Event(**body.model_dump())
    s.add(e)
    s.flush()
    audit(s, user.username, "event", e.id, "add")
    s.commit()
    return {"id": e.id}


@router.post("/events/{event_id}/registrations", status_code=201)
def register(event_id: int, body: Registration, user: m.User = Depends(require("events.manage")), s: Session = Depends(get_db)):
    if s.get(m.Event, event_id) is None:
        raise HTTPException(404, "Event not found")
    if s.scalar(select(m.EventPass.id).where(m.EventPass.event_id == event_id, m.EventPass.mobile == body.mobile,
                                              m.EventPass.status != "cancelled")):
        raise HTTPException(409, "This mobile number is already registered")
    s.add(m.EventPass(event_id=event_id, **body.model_dump()))
    s.commit()
    return {"ok": True}


@router.post("/events/{event_id}/import")
def import_registrations(event_id: int, file: UploadFile = File(...), user: m.User = Depends(require("events.manage")), s: Session = Depends(get_db)):
    """Registrations from the Jotform Excel download. A mobile already registered is skipped, so the file can be uploaded again."""
    if s.get(m.Event, event_id) is None:
        raise HTTPException(404, "Event not found")
    try:
        rows = load_workbook(BytesIO(file.file.read(10 * 1024 * 1024)), read_only=True, data_only=True).active.iter_rows(values_only=True)
        head = [str(c or "").strip().lower() for c in next(rows)]
    except Exception:
        raise HTTPException(422, "This is not an Excel (.xlsx) file")
    find = lambda words: [i for i, h in enumerate(head) if any(w in h for w in words)]
    names = find(["first name", "last name"]) or find(["name"])[:1]
    mobile = find(["mobile", "phone", "whatsapp", "contact"])[:1]
    count = [i for i in find(["person", "guest", "how many", "number of", "seats", "attending"]) if i not in names + mobile][:1]
    if not names or not mobile:
        raise HTTPException(422, "The file needs a name column and a mobile column")
    seen = set(s.scalars(select(m.EventPass.mobile).where(m.EventPass.event_id == event_id, m.EventPass.status != "cancelled")))
    added, already, problems = 0, 0, []
    for n, row in enumerate(rows, start=2):
        name = " ".join(filter(None, (_txt(row[i]) for i in names)))
        number = "".join(c for c in (_txt(row[mobile[0]]) or "") if c.isdigit())
        if not name and not number:
            continue
        number = "973" + number if len(number) == 8 else number
        text = _txt(row[count[0]]) if count else "1"
        persons = int(text) if text and text.isdigit() else 1 if not text else 0
        if len(name) < 2 or not 6 <= len(number) <= 20 or not 1 <= persons <= 20:
            problems.append(f"Row {n}: check the name, mobile and number of persons (1 to 20)")
        elif number in seen:
            already += 1
        else:
            seen.add(number)
            s.add(m.EventPass(event_id=event_id, name=name[:200], mobile=number, persons=persons))
            added += 1
    audit(s, user.username, "event", event_id, "import", after={"added": added})
    s.commit()
    return {"added": added, "already": already, "problems": problems}


def _issue(s: Session, p: m.EventPass):
    event = s.get(m.Event, p.event_id)
    issued = s.scalars(select(m.EventPass.id).where(m.EventPass.event_id == event.id, m.EventPass.status == "issued")).all()
    if len(issued) >= event.pass_limit:
        raise HTTPException(409, "The pass limit for this event is reached")
    p.status, p.code = "issued", p.code or new_code("E")
    s.flush()


@router.post("/events/{event_id}/issue-all")
def issue_all(event_id: int, user: m.User = Depends(require("passes.issue")), s: Session = Depends(get_db)):
    event = s.get(m.Event, event_id)
    if event is None or not event.approve_all:
        raise HTTPException(409, "This event needs each registration to be approved")
    rows = s.scalars(select(m.EventPass).where(m.EventPass.event_id == event_id, m.EventPass.status == "pending")).all()
    for p in rows:
        _issue(s, p)
    audit(s, user.username, "event", event_id, "issue_all", after={"count": len(rows)})
    s.commit()
    return {"issued": len(rows)}


@router.post("/passes/{pass_id}/{action}")
def pass_action(pass_id: int, action: str, user: m.User = Depends(require("passes.issue")), s: Session = Depends(get_db)):
    p = s.get(m.EventPass, pass_id)
    if p is None or action not in ("issue", "cancel"):
        raise HTTPException(404, "Not found")
    if action == "issue":
        _issue(s, p)
    else:
        p.status = "cancelled"
    audit(s, user.username, "event_pass", p.id, action)
    s.commit()
    return {"status": p.status}


@router.get("/public/pass/{code}")
def public_pass(code: str, s: Session = Depends(get_db)):
    if not s.scalar(select(m.EventPass.id).where(m.EventPass.code == code, m.EventPass.status == "issued")):
        raise HTTPException(404, "Pass not found")
    return _qr(code)
