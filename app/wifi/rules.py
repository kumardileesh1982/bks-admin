"""Who may use the member Wi-Fi, and how much is left today. Reads the membership; never changes it."""
from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as m
from ..access_rules import STATUS, grace_days
from ..api_family import card_allowed
from ..api_members import today
from ..numbers import number_of
from ..reports import paid_dates
from .models import WifiBlock, WifiUsage

SETTINGS = {  # key: (label, default, lowest, highest)
    "wifi_on": ("Member Wi-Fi is on", 0, 0, 1),
    "wifi_paid": ("Only when the membership is paid up to date (the grace days of the gate count too)", 1, 0, 1),
    "wifi_family": ("Spouse and children may use it", 1, 0, 1),
    "wifi_minutes": ("Minutes a day for each person (0 = no limit)", 240, 0, 1440),
    "wifi_mb": ("Data a day for each person in MB (0 = no limit)", 1024, 0, 1_000_000),
    "wifi_devices": ("Devices for each person", 2, 1, 10),
    "wifi_down": ("Download speed in Mbps (0 = no limit)", 10, 0, 100),
    "wifi_up": ("Upload speed in Mbps (0 = no limit)", 5, 0, 100),
    "wifi_remember": ("A known device connects again without a code", 0, 0, 1),
    "wifi_keep": ("Days to keep the login history", 90, 7, 730),
}
MB = 1024 * 1024


def settings(s: Session) -> dict[str, int]:
    have = dict(s.execute(select(m.Setting.key, m.Setting.value).where(m.Setting.key.in_(SETTINGS))).all())
    return {k: int(have.get(k, v[1])) for k, v in SETTINGS.items()}


@dataclass
class Person:
    key: str
    member: m.Member
    family: m.FamilyMember | None = None

    @property
    def name(self) -> str:
        return (self.family or self.member).name

    @property
    def number(self) -> str:
        return (number_of(self.member.member_number, self.family.digit) if self.family else None) or self.member.member_number


def key_of(member: m.Member, family: m.FamilyMember | None = None) -> str:
    return f"F{family.id}" if family else f"M{member.id}"


def person(s: Session, key: str) -> Person | None:
    if key[:1] not in "MF" or not key[1:].isdigit():
        return None
    if key[0] == "M":
        x = s.get(m.Member, int(key[1:]))
        return Person(key, x) if x else None
    f = s.get(m.FamilyMember, int(key[1:]))
    return Person(key, s.get(m.Member, f.member_id), f) if f else None


def refusal(s: Session, who: Person, conf: dict[str, int]) -> str | None:
    """Why this person may not use the Wi-Fi, or nothing."""
    if not conf["wifi_on"]:
        return "Member Wi-Fi is switched off"
    if who.member.status != "active":
        return STATUS.get(who.member.status, "The membership is not active")
    if who.family:
        if not conf["wifi_family"]:
            return "Wi-Fi is only for the main member"
        ok, note = card_allowed(s, who.family)
        if not ok:
            return note
    if s.get(WifiBlock, who.key):
        return "Wi-Fi is blocked for you. Please ask the BKS office"
    if conf["wifi_paid"]:
        paid = paid_dates(s, who.member.id).get(who.member.id)
        if paid is None or today() > paid + timedelta(days=grace_days(s)):
            return "The membership dues are not paid up to date"
    return None


@dataclass
class Left:
    used_seconds: int
    used_bytes: int
    minutes: int | None  # nothing: no limit
    mb: int | None

    @property
    def over(self) -> str | None:
        return "The Wi-Fi time of today is used" if self.minutes == 0 else "The Wi-Fi data of today is used" if self.mb == 0 else None


def left(s: Session, key: str, conf: dict[str, int]) -> Left:
    u = s.get(WifiUsage, (today(), key))
    seconds, size = (u.seconds, u.down + u.up) if u else (0, 0)
    return Left(seconds, size, max(0, conf["wifi_minutes"] - seconds // 60) if conf["wifi_minutes"] else None, max(0, conf["wifi_mb"] - size // MB) if conf["wifi_mb"] else None)


def now() -> int:
    return int(time.time())
