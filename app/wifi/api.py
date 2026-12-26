"""The office page, the BKS Elite app, and the sign-in page that opens when a device joins the Wi-Fi."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Literal

import segno
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from .. import models as m
from ..api_access import BAHRAIN, excel
from ..api_me import Person as AppUser, signed_in
from ..api_members import today
from ..auth import require, require_any
from ..deps import get_db
from ..services import audit
from . import service as w
from .hardware import KINDS, Hardware, Problem, clean_mac
from .models import WifiBlock, WifiDevice, WifiEvent, WifiSession, WifiUsage
from .rules import MB, SETTINGS, Person, key_of, left, now, person, refusal, settings

router = APIRouter()
VIEW, MANAGE = require_any("wifi.view", "wifi.manage"), require("wifi.manage")
_at = lambda t: datetime.fromtimestamp(t, timezone.utc) if t else None
_mb = lambda n: round(n / MB, 1)
TEXT = ("1. Turn on Wi-Fi and join the network BKS Members Wi-Fi.\n2. A sign-in page opens by itself. If it does not, open the browser.\n"
        "3. In BKS Elite, open More, then Wi-Fi Access, and press Make a code.\n4. Write the code on the sign-in page.")


def names(s: Session, keys) -> dict[str, dict]:
    """Name and number of many people with two questions."""
    ids = {k: {int(x[1:]) for x in keys if x and x[0] == k} for k in "MF"}
    out = {}
    from ..numbers import number_of
    for i, name, number in s.execute(select(m.Member.id, m.Member.name, m.Member.member_number).where(m.Member.id.in_(ids["M"]))):
        out[f"M{i}"] = {"name": name, "number": number, "main": number}
    for i, name, digit, number in s.execute(select(m.FamilyMember.id, m.FamilyMember.name, m.FamilyMember.digit, m.Member.member_number).join(m.Member, m.Member.id == m.FamilyMember.member_id).where(m.FamilyMember.id.in_(ids["F"]))):
        out[f"F{i}"] = {"name": name, "number": number_of(number, digit) or number, "main": number}
    return out


NOBODY = {"name": "Unknown", "number": "", "main": None}


# ---- office --------------------------------------------------------------
def _totals(s: Session, start: date, end: date) -> dict:
    n, sec, down, up = s.execute(select(func.count(func.distinct(WifiUsage.who)), func.sum(WifiUsage.seconds), func.sum(WifiUsage.down), func.sum(WifiUsage.up)).where(WifiUsage.day.between(start, end))).one()
    return {"people": n, "minutes": int(sec or 0) // 60, "down_mb": _mb(int(down or 0)), "up_mb": _mb(int(up or 0))}


@router.get("/wifi/overview")
def overview(user: m.User = Depends(VIEW), s: Session = Depends(get_db)):
    hw, conf, row, problem = w.hardware(s), settings(s), s.get(m.Setting, "wifi_hardware"), s.get(m.Setting, "wifi_error")
    rows = s.scalars(select(WifiSession).where(WifiSession.state == "active").order_by(WifiSession.started.desc()).limit(300)).all()
    who = names(s, [x.who for x in rows])
    return {"on": bool(conf["wifi_on"]), "started": w.started(s), "hardware": {"kind": row.value if row else "none", "name": hw.name, "real": hw.real, "missing": hw.missing(), "error": problem.value if problem else None},
            "today": _totals(s, today(), today()), "connected": [{"id": x.id, "key": x.who, **who.get(x.who, NOBODY), "device": x.device, "mac": x.mac, "place": x.place, "started": _at(x.started), "until": _at(x.until),
                                                                "minutes": x.seconds // 60, "mb": _mb(x.down + x.up), "online": x.online} for x in rows]}


@router.get("/wifi/settings")
def get_settings(user: m.User = Depends(MANAGE), s: Session = Depends(get_db)):
    conf, row, text = settings(s), s.get(m.Setting, "wifi_hardware"), s.get(m.MessageText, "wifi")
    return {"settings": [{"key": k, "label": label, "value": conf[k], "low": low, "high": high} for k, (label, _, low, high) in SETTINGS.items()],
            "hardware": row.value if row else "none", "kinds": [{"code": k, "name": "Not installed yet" if k == "none" else c.name, "missing": c().missing()} for k, c in KINDS.items()], "text": text.body if text else TEXT}


class Save(BaseModel):
    settings: dict[str, int]
    hardware: Literal["none", "practice", "unifi"]
    text: str = Field(TEXT, max_length=1500)


@router.put("/wifi/settings")
def save_settings(body: Save, user: m.User = Depends(MANAGE), s: Session = Depends(get_db)):
    for k, v in body.settings.items():
        if k not in SETTINGS:
            raise HTTPException(422, "Unknown setting")
        label, _, low, high = SETTINGS[k]
        if not low <= v <= high:
            raise HTTPException(422, f"{label}: enter a number from {low} to {high}")
    before, old = settings(s), s.get(m.Setting, "wifi_hardware")
    kind, on = old.value if old else "none", body.settings.get("wifi_on", before["wifi_on"])
    if on and body.hardware == "none":
        raise HTTPException(409, "Choose the hardware first. Until it is installed, choose Practice to try the pages")
    if on and (missing := KINDS[body.hardware]().missing()):
        raise HTTPException(409, "Add " + " and ".join(missing) + " in Render first")
    if kind != body.hardware or before["wifi_on"] and not on:
        w.close_all(s, "Wi-Fi was switched off or changed by the office")
    for k, v in body.settings.items():
        s.merge(m.Setting(key=k, value=str(v)))
    s.merge(m.Setting(key="wifi_hardware", value=body.hardware))
    s.merge(m.MessageText(key="wifi", subject="Wi-Fi instructions", body=body.text.strip() or TEXT))
    audit(s, user.username, "wifi", 0, "settings", before={**before, "hardware": kind}, after={**body.settings, "hardware": body.hardware})
    s.commit()
    return {"ok": True}


@router.post("/wifi/test")
def test(user: m.User = Depends(MANAGE), s: Session = Depends(get_db)):
    hw = w.hardware(s)
    s.commit()
    try:
        text = hw.test()
    except Problem as e:
        raise HTTPException(502, str(e))
    audit(s, user.username, "wifi", 0, "test", after={"hardware": hw.name})
    s.commit()
    return {"text": text}


@router.post("/wifi/sessions/{session_id}/stop")
def stop(session_id: int, user: m.User = Depends(MANAGE), s: Session = Depends(get_db)):
    x = s.get(WifiSession, session_id)
    if x is None or x.state not in ("active", "pending"):
        raise HTTPException(409, "This device is not connected any more")
    audit(s, user.username, "wifi", x.id, "disconnect", after={"who": x.who, "mac": x.mac})
    w.close(s, x, "Disconnected by the office")
    s.refresh(x)
    return {"done": x.state == "ended"}


@router.get("/wifi/people")
def people(q: str = "", blocked: bool = False, user: m.User = Depends(VIEW), s: Session = Depends(get_db)):
    """Members and their family, to see the use of one person or to block."""
    q, M, F = q.strip(), m.Member, m.FamilyMember
    if blocked:
        keys = s.scalars(select(WifiBlock.who).order_by(WifiBlock.on.desc()).limit(200)).all()
    elif len(q) < 2:
        raise HTTPException(422, "Write a name or a membership number")
    else:
        like, main = f"%{q}%", q[:-1] + "0" if q.isdigit() else q
        ids = s.scalars(select(M.id).where(or_(M.name.ilike(like), M.member_number.like(q + "%"), M.member_number == main, M.id.in_(select(F.member_id).where(F.active, F.name.ilike(like))))).order_by(M.name).limit(30)).all()
        family: dict[int, list[int]] = {}
        for i, owner in s.execute(select(F.id, F.member_id).where(F.active, F.member_id.in_(ids)).order_by(F.digit, F.id)):
            family.setdefault(owner, []).append(i)
        keys = [k for i in ids for k in (f"M{i}", *(f"F{f}" for f in family.get(i, [])))]
    conf, out = {**settings(s), "wifi_on": 1}, []
    for k in keys[:100]:
        p = person(s, k)
        if p is None:
            continue
        b, rest = s.get(WifiBlock, k), left(s, k, conf)
        out.append({"key": k, "name": p.name, "number": p.number, "main": p.member.member_number, "family": bool(p.family), "refusal": refusal(s, p, conf), "blocked": {"reason": b.reason, "by": b.by, "on": b.on} if b else None,
                    "minutes": rest.used_seconds // 60, "mb": _mb(rest.used_bytes)})
    return out


@router.get("/wifi/people/{key}")
def one(key: str, user: m.User = Depends(VIEW), s: Session = Depends(get_db)):
    p = person(s, key)
    if p is None:
        raise HTTPException(404, "Not found")
    days = s.scalars(select(WifiUsage).where(WifiUsage.who == key, WifiUsage.day > today() - timedelta(days=31)).order_by(WifiUsage.day.desc()))
    return {"name": p.name, "number": p.number, "devices": _devices(s, key), "history": _history(s, key, 50),
            "days": [{"day": u.day, "minutes": u.seconds // 60, "down_mb": _mb(u.down), "up_mb": _mb(u.up)} for u in days]}


class Why(BaseModel):
    reason: str = Field(min_length=3, max_length=300)


@router.post("/wifi/people/{key}/block")
def block(key: str, body: Why, user: m.User = Depends(MANAGE), s: Session = Depends(get_db)):
    p = person(s, key)
    if p is None:
        raise HTTPException(404, "Not found")
    audit(s, user.username, "wifi", 0, "block", after={"who": key, "reason": body.reason.strip()})
    w.block(s, p, body.reason.strip(), user.username)
    return {"ok": True}


@router.post("/wifi/people/{key}/unblock")
def unblock(key: str, user: m.User = Depends(MANAGE), s: Session = Depends(get_db)):
    b = s.get(WifiBlock, key)
    if b:
        audit(s, user.username, "wifi", 0, "unblock", before={"who": key, "reason": b.reason})
        s.delete(b)
        s.commit()
    return {"ok": True}


@router.post("/wifi/devices/{device_id}/remove")
def office_remove(device_id: int, user: m.User = Depends(MANAGE), s: Session = Depends(get_db)):
    d = s.get(WifiDevice, device_id)
    if d is None:
        raise HTTPException(404, "Not found")
    audit(s, user.username, "wifi", d.id, "remove_device", before={"who": d.who, "mac": d.mac})
    w.remove_device(s, d, "Device removed by the office")
    return {"ok": True}


@router.get("/wifi/history")
def history(day_from: date | None = None, day_to: date | None = None, result: Literal["", "ok", "refused"] = "", user: m.User = Depends(VIEW), s: Session = Depends(get_db)):
    start, end = _range(day_from, day_to)
    sec = lambda d: int(datetime(d.year, d.month, d.day, tzinfo=BAHRAIN).timestamp())
    q = select(WifiEvent).where(WifiEvent.at >= sec(start), WifiEvent.at < sec(end + timedelta(days=1)))
    if result:
        q = q.where(WifiEvent.ok.is_(result == "ok"))
    rows = s.scalars(q.order_by(WifiEvent.id.desc()).limit(300)).all()
    who = names(s, [x.who for x in rows])
    return [{"at": _at(x.at), **(who.get(x.who, NOBODY) if x.who else NOBODY), "device": x.device, "mac": x.mac, "ok": x.ok, "text": x.text} for x in rows]


def _range(a: date | None, b: date | None) -> tuple[date, date]:
    end = b or today()
    start = a or end - timedelta(days=6)
    if end < start or (end - start).days > 366:
        raise HTTPException(422, "Check the dates. At most one year")
    return start, end


@router.get("/wifi/report")
def report(day_from: date | None = None, day_to: date | None = None, user: m.User = Depends(VIEW), s: Session = Depends(get_db)):
    start, end = _range(day_from, day_to)
    size = func.sum(WifiUsage.down + WifiUsage.up)
    days = s.execute(select(WifiUsage.day, func.count(), func.sum(WifiUsage.seconds), size).where(WifiUsage.day.between(start, end)).group_by(WifiUsage.day).order_by(WifiUsage.day)).all()
    top = s.execute(select(WifiUsage.who, func.count(), func.sum(WifiUsage.seconds), size).where(WifiUsage.day.between(start, end)).group_by(WifiUsage.who).order_by(size.desc(), func.sum(WifiUsage.seconds).desc()).limit(50)).all()
    who = names(s, [x[0] for x in top])
    return {"from": start, "to": end, "total": _totals(s, start, end), "days": [{"day": d, "people": n, "minutes": int(t) // 60, "mb": _mb(int(b))} for d, n, t, b in days],
            "people": [{"key": k, **who.get(k, NOBODY), "days": n, "minutes": int(t) // 60, "mb": _mb(int(b))} for k, n, t, b in top]}


@router.get("/wifi/report.xlsx")
def report_file(day_from: date | None = None, day_to: date | None = None, user: m.User = Depends(VIEW), s: Session = Depends(get_db)):
    start, end = _range(day_from, day_to)
    rows = s.scalars(select(WifiUsage).where(WifiUsage.day.between(start, end)).order_by(WifiUsage.day, WifiUsage.who)).all()
    who = names(s, {x.who for x in rows})
    audit(s, user.username, "wifi", 0, "export_report", after={"from": str(start), "to": str(end), "rows": len(rows)})
    s.commit()
    return excel(["Date", "Number", "Name", "Main member number", "Minutes", "Download (MB)", "Upload (MB)"],
                 [[x.day, (p := who.get(x.who, NOBODY))["number"], p["name"], p["main"], x.seconds // 60, _mb(x.down), _mb(x.up)] for x in rows])


# ---- BKS Elite -----------------------------------------------------------
def me(user: AppUser = Depends(signed_in)) -> Person:
    return Person(key_of(user.member, user.family), user.member, user.family)


def _devices(s: Session, key: str) -> list[dict]:
    on = {x.mac: x for x in s.scalars(select(WifiSession).where(WifiSession.who == key, WifiSession.state == "active"))}
    return [{"id": d.id, "name": d.name, "mac_end": d.mac[-5:], "last_seen": _at(d.last_seen), "connected": d.mac in on, "until": _at(on[d.mac].until) if d.mac in on else None}
            for d in s.scalars(select(WifiDevice).where(WifiDevice.who == key).order_by(WifiDevice.last_seen.desc()))]


def _history(s: Session, key: str, most: int) -> list[dict]:
    return [{"at": _at(x.at), "device": x.device, "ok": x.ok, "text": x.text} for x in s.scalars(select(WifiEvent).where(WifiEvent.who == key).order_by(WifiEvent.id.desc()).limit(most))]


@router.get("/member-app/wifi")
def app_page(who: Person = Depends(me), s: Session = Depends(get_db)):
    conf, text = settings(s), s.get(m.MessageText, "wifi")
    if not w.started(s):
        return {"started": False}
    why, rest = refusal(s, who, conf), left(s, who.key, conf)
    return {"started": True, "test": not w.hardware(s).real, "allowed": why is None and not rest.over, "reason": why or rest.over, "text": text.body if text else TEXT, "devices": _devices(s, who.key), "max_devices": conf["wifi_devices"], "history": _history(s, who.key, 20),
            "minutes": {"limit": conf["wifi_minutes"] or None, "used": rest.used_seconds // 60, "left": rest.minutes}, "mb": {"limit": conf["wifi_mb"] or None, "used": _mb(rest.used_bytes), "left": rest.mb}}


@router.post("/member-app/wifi/code")
def app_code(request: Request, who: Person = Depends(me), s: Session = Depends(get_db)):
    """A new code and its QR. The QR holds the address of the sign-in page and the code, nothing about the person."""
    if not w.started(s):
        raise HTTPException(409, "Member Wi-Fi is not started yet")
    if why := refusal(s, who, conf := settings(s)) or left(s, who.key, conf).over:
        raise HTTPException(409, why)
    code = w.new_code(s, who.key)
    s.commit()
    base = f"{request.headers.get('x-forwarded-proto', request.url.scheme)}://{request.url.netloc}"
    return {"code": f"{code[:4]}-{code[4:]}", "seconds": w.CODE_SECONDS, "qr": segno.make_qr(f"{base}/static/wifi.html#c={code}", error="m").svg_data_uri(scale=8, border=2)}


def _own(s: Session, who: Person, device_id: int) -> WifiDevice:
    d = s.get(WifiDevice, device_id)
    if d is None or d.who != who.key:
        raise HTTPException(404, "Device not found")
    return d


@router.post("/member-app/wifi/devices/{device_id}/{action}")
def app_device(device_id: int, action: Literal["remove", "disconnect"], who: Person = Depends(me), s: Session = Depends(get_db)):
    d = _own(s, who, device_id)
    if action == "remove":
        w.remove_device(s, d, "Device removed in the app")
    else:
        w.close_all(s, "Disconnected in the app", WifiSession.mac == d.mac, WifiSession.who == who.key)
    return {"ok": True}


# ---- the sign-in page (captive portal) -----------------------------------
@router.get("/guest/s/{site}/", include_in_schema=False)
@router.get("/guest/s/{site}", include_in_schema=False)
def from_unifi(site: str, request: Request):
    """UniFi sends a new device here. The address of the device goes behind the # so it is not in any server log of the next page."""
    from urllib.parse import urlencode
    q = request.query_params
    keep = {k: v[:100] for k, v in (("id", q.get("id")), ("ap", q.get("ap")), ("ssid", q.get("ssid"))) if v}
    return RedirectResponse("/static/wifi.html#" + urlencode(keep), 302)


def _tries(s: Session, mac: str):
    """Stop guessing codes. Counts wrong codes of this device and of everybody."""
    wrong = lambda *x: s.scalar(select(func.count()).select_from(WifiEvent).where(WifiEvent.at > now() - 600, WifiEvent.text == WRONG, *x))
    if wrong(WifiEvent.mac == mac) >= 8 or wrong() >= 2000:
        raise HTTPException(429, "Too many wrong codes. Please wait 10 minutes")


WRONG = "Wrong or old code"


@router.get("/wifi/portal")
def portal(mac: str = "", s: Session = Depends(get_db)):
    d, conf = None, settings(s)
    if conf["wifi_remember"] and (clean := clean_mac(mac)):
        d = s.scalar(select(WifiDevice.id).where(WifiDevice.mac == clean))
    text = s.get(m.MessageText, "wifi")
    return {"started": w.started(s), "known": bool(d), "text": text.body if text else TEXT}


class Connect(BaseModel):
    mac: str = Field(max_length=20)
    code: str | None = Field(None, max_length=20)
    known: bool = False  # a device that connected before, when the office allows it without a code
    place: str | None = Field(None, max_length=100)
    device: str = Field("Device", max_length=60)


@router.post("/wifi/portal/connect")
def portal_connect(body: Connect, authorization: str = Header(""), s: Session = Depends(get_db)):
    """With the code from BKS Elite, or signed in with the email (the same sign-in as the app)."""
    if not w.started(s):
        raise HTTPException(409, "Member Wi-Fi is not started yet")
    mac = clean_mac(body.mac)
    if mac is None:
        raise HTTPException(422, "Join the BKS Members Wi-Fi first. The sign-in page then opens by itself")
    device = " ".join(body.device.split())[:60] or "Device"
    if body.code:
        _tries(s, mac)
        key = w.use_code(s, body.code)
        if key is None:
            w.log(s, None, mac, False, WRONG, device)
            s.commit()
            raise HTTPException(401, "Wrong or old code. Make a new one in BKS Elite")
        s.commit()
        who = person(s, key)
    elif body.known and settings(s)["wifi_remember"]:
        d = s.scalar(select(WifiDevice).where(WifiDevice.mac == mac))
        who = person(s, d.who) if d else None
        device = d.name if d else device
    else:
        x = signed_in(authorization, s)
        who = Person(key_of(x.member, x.family), x.member, x.family)
    if who is None:
        raise HTTPException(401, "Please use a code or sign in")
    try:
        return w.connect(s, who, mac, device, body.place)
    except w.Refused as e:
        raise HTTPException(409, str(e))
