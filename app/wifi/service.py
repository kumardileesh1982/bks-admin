"""Connect, disconnect, block and count. The database is always saved before the hardware is asked, so a slow console never holds it."""
from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
import threading

from sqlalchemy import delete, func, select, text
from sqlalchemy.orm import Session

from .. import models as m
from ..api_members import today
from ..security import _secret
from .hardware import KINDS, Hardware, Problem
from .models import WifiBlock, WifiCode, WifiDevice, WifiEvent, WifiSession, WifiUsage
from .rules import Person, left, now, person, refusal, settings

CODE_SECONDS = 300
LETTERS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no letters that look alike
OPEN = ("pending", "active", "ending")
GAP = 1800  # a longer time without asking the hardware is not counted as use. 30 devices a minute: enough for 900 devices


class Refused(Exception):
    pass


def hardware(s: Session) -> Hardware:
    row = s.get(m.Setting, "wifi_hardware")
    return KINDS.get(row.value if row else "none", Hardware)()


def started(s: Session) -> bool:
    """On, and with hardware chosen."""
    return bool(settings(s)["wifi_on"]) and type(hardware(s)) is not Hardware


def log(s: Session, who: str | None, mac: str | None, ok: bool, words: str, device: str | None = None):
    s.add(WifiEvent(at=now(), who=who, mac=mac, device=device, ok=ok, text=words[:200]))


# ---- the code in the QR --------------------------------------------------
def _print(code: str) -> str:
    return hmac.new(_secret().encode(), f"wifi:{code}".encode(), hashlib.sha256).hexdigest()


def clean_code(text_: str) -> str:
    return "".join(c for c in text_.upper() if c in LETTERS)


def new_code(s: Session, who: str) -> str:
    """A person has one code at a time. It is random and says nothing about the person."""
    s.execute(delete(WifiCode).where((WifiCode.who == who) | (WifiCode.expires < now())))
    code = "".join(secrets.choice(LETTERS) for _ in range(8))
    s.add(WifiCode(hash=_print(code), who=who, expires=now() + CODE_SECONDS))
    return code


def use_code(s: Session, code: str) -> str | None:
    """Whose code it is. It is deleted in the same step, so two devices cannot use it together."""
    return s.scalar(delete(WifiCode).where(WifiCode.hash == _print(clean_code(code)), WifiCode.expires >= now()).returning(WifiCode.who).execution_options(synchronize_session=False))


# ---- connect and disconnect ----------------------------------------------
def _refuse(s: Session, who: Person, mac: str, device: str, why: str):
    log(s, who.key, mac, False, why, device)
    s.commit()
    raise Refused(why)


def connect(s: Session, who: Person, mac: str, device: str, place: str | None = None) -> dict:
    conf, hw = settings(s), hardware(s)
    s.scalar(select(m.Member.id).where(m.Member.id == who.member.id).with_for_update())  # two devices at the same moment cannot pass the limit together
    why = refusal(s, who, conf)
    if why:
        _refuse(s, who, mac, device, why)
    rest = left(s, who.key, conf)
    if rest.over:
        _refuse(s, who, mac, device, rest.over)
    d = s.scalar(select(WifiDevice).where(WifiDevice.mac == mac))
    if d is None or d.who != who.key:
        n = s.scalar(select(func.count()).select_from(WifiDevice).where(WifiDevice.who == who.key))
        if n >= conf["wifi_devices"]:
            _refuse(s, who, mac, device, f"You already have {n} device{'s' if n > 1 else ''}. Remove one in BKS Elite, Wi-Fi Access")
    fresh = d is None
    if fresh:
        d = WifiDevice(who=who.key, mac=mac, name=device, first_seen=now(), last_seen=now())
        s.add(d)
    else:  # the last person who signed in on a shared device has it
        d.who, d.name, d.last_seen = who.key, device, now()
    for x in s.scalars(select(WifiSession).where(WifiSession.mac == mac, WifiSession.state.in_(OPEN))):
        _count(s, x)
        x.state, x.ended, x.reason = "ended", now(), "Connected again"
    minutes = min(rest.minutes or 1440, 1440)
    x = WifiSession(who=who.key, mac=mac, device=device, place=place, state="pending", started=now(), until=now() + minutes * 60, checked=now())
    s.add(x)
    s.commit()
    try:
        hw.allow(mac, minutes, rest.mb, conf["wifi_down"] or None, conf["wifi_up"] or None)
    except Problem as e:
        x.state, x.ended, x.reason = "failed", now(), str(e)[:100]
        if fresh:
            s.delete(d)  # it never worked, so it does not take a place
        log(s, who.key, mac, False, str(e), device)
        s.commit()
        raise Refused(str(e) if not hw.real or "not connected to the BKS Wi-Fi" in str(e) else "The Wi-Fi did not answer. Please try again, or ask the BKS office")
    s.refresh(x)
    if x.state == "ending":  # blocked while the hardware was working
        close(s, x, x.reason or "Stopped")
        raise Refused("Wi-Fi was stopped. Please ask the BKS office")
    x.state = "active"
    log(s, who.key, mac, True, "Connected", device)
    s.commit()
    return {"minutes": rest.minutes, "mb": rest.mb, "until": x.until, "test": not hw.real}


def close(s: Session, x: WifiSession, why: str, sure: bool = True):
    """End a session. When the hardware does not answer it stays 'ending' and is tried again every minute."""
    if x.state in ("ended", "failed"):
        return
    waiting = x.state == "pending"
    if x.state == "active":
        _count(s, x)
        log(s, x.who, x.mac, True, why, x.device)
    x.state, x.reason, x.ended = "ending", why[:100], x.ended or now()
    s.commit()
    if waiting:
        return  # connect() sees it and closes it
    try:
        if sure:
            hardware(s).stop(x.mac)
        x.state = "ended"
        s.commit()
    except Problem as e:
        logging.warning("Wi-Fi: %s", e)


def close_all(s: Session, why: str, *where) -> int:
    rows = s.scalars(select(WifiSession).where(WifiSession.state.in_(("pending", "active")), *where)).all()
    for x in rows:
        close(s, x, why)
    return len(rows)


def remove_device(s: Session, d: WifiDevice, why: str):
    mac, who = d.mac, d.who
    s.delete(d)
    log(s, who, mac, True, why, d.name)
    s.commit()
    close_all(s, why, WifiSession.mac == mac)


def block(s: Session, who: Person, reason: str, by: str):
    s.merge(WifiBlock(who=who.key, reason=reason[:300], by=by, on=today()))
    s.execute(delete(WifiCode).where(WifiCode.who == who.key))
    log(s, who.key, None, False, "Blocked by the office")
    s.commit()
    close_all(s, "Blocked by the office", WifiSession.who == who.key)


# ---- counting ------------------------------------------------------------
def _count(s: Session, x: WifiSession, down: int | None = None, up: int | None = None):
    """Add what was used since the last time to the day of the person."""
    t = now()
    seconds = t - x.checked if x.online and 0 < t - x.checked <= GAP else 0
    new = lambda seen, before: 0 if seen is None else seen - before if seen >= before else seen  # the hardware may start from 0 again
    d, u = new(down, x.down), new(up, x.up)
    x.checked, x.seconds = t, x.seconds + seconds
    x.down, x.up = x.down if down is None else down, x.up if up is None else up
    if seconds or d or u:
        row = s.get(WifiUsage, (today(), x.who))
        if row is None:
            row = WifiUsage(day=today(), who=x.who, seconds=0, down=0, up=0)
            s.add(row)
        row.seconds, row.down, row.up = row.seconds + seconds, row.down + d, row.up + u
        s.flush()


def sync(s: Session, most: int = 30) -> int:
    """Every minute: ask the hardware, count, and stop whoever may not go on. The longest unchecked first; UniFi allows 100 questions a minute."""
    rows = s.scalars(select(WifiSession).where(WifiSession.state.in_(OPEN)).order_by(WifiSession.checked).limit(most)).all()
    if not rows:
        return 0
    conf, hw, done = settings(s), hardware(s), 0
    for x in rows:
        if x.state == "ending":
            if now() - x.started > 90:
                try:
                    hw.stop(x.mac)
                    x.state = "ended"
                except Problem:
                    x.checked = now()
                    x.state = "ended" if now() > x.until else "ending"  # the hardware ends it by itself at this time
                s.commit()
            continue
        if x.state == "pending":
            if now() - x.started > 120:  # the server was started again in the middle
                close(s, x, "Not finished")
            continue
        who = person(s, x.who)
        if now() >= x.until:
            close(s, x, "The time is over")
            continue
        why = refusal(s, who, conf) if who else "Not a member any more"
        if why:
            close(s, x, why)
            continue
        s.commit()
        try:
            seen = hw.look(x.mac)
        except Problem as e:
            logging.warning("Wi-Fi: %s", e)
            s.merge(m.Setting(key="wifi_error", value=str(e)[:200]))
            s.commit()
            break
        s.refresh(x)
        if x.state != "active":
            continue
        _count(s, x, seen.down, seen.up)
        x.online = seen.online
        done += 1
        if seen.online and not seen.allowed:
            close(s, x, "The Wi-Fi hardware ended it", sure=False)
            continue
        if seen.online and (d := s.scalar(select(WifiDevice).where(WifiDevice.mac == x.mac))):
            d.last_seen = now()
        over = left(s, x.who, conf).over
        s.commit()
        if over:
            close(s, x, over)
    if done and (row := s.get(m.Setting, "wifi_error")):
        s.delete(row)
    s.commit()
    return done


def clean(s: Session):
    """Old history goes away. The daily totals stay for the reports."""
    old = now() - settings(s)["wifi_keep"] * 86400
    s.execute(delete(WifiEvent).where(WifiEvent.at < old))
    s.execute(delete(WifiSession).where(WifiSession.started < old, WifiSession.state.in_(("ended", "failed"))))
    s.execute(delete(WifiCode).where(WifiCode.expires < now()))
    s.commit()


def worker(session_factory, stop: threading.Event):
    n = 0
    while not stop.wait(60):
        try:
            with session_factory() as lock, session_factory() as s:
                if lock.get_bind().dialect.name == "postgresql" and not lock.scalar(text("select pg_try_advisory_xact_lock(740023)")):
                    continue  # another copy of the program does it
                sync(s)
                if n % 1440 == 0:
                    clean(s)
                n += 1
        except Exception:
            logging.exception("Wi-Fi")
