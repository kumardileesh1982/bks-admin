"""Who may enter, and until when. This is the only place where the rule is written.

The screens, the QR check, the door devices and the number plate cameras all use it:
1. On hold or left: never, for the member and the whole family. A manual allow does not change this.
2. A manual allow or block by staff, until its end date.
3. Otherwise the membership must be paid, counting the grace days.
4. Family follows the member. A child's card also stops after the age limit (25, a setting).
5. The entry mode of a door or an event decides whether members, registered guests, only registered people, only VIPs or only chosen categories may enter.
   A VIP is a member (with the family) or an event guest marked as VIP by staff. The normal mode is Members only.
6. Staff, guests who stay at BKS and others are added by hand (AccessPerson). They enter in every mode when "always" is on,
   otherwise like a member; with their own dates and never by dues.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import models as m
from .groups import of, vip_id
from .numbers import number_of
from .reports import paid_dates

CHILD_AGE = 25
CARD_MAX = 20  # longest card number a Hikvision reader keeps


MODES = {"members": "Members only", "guests_members": "Registered guests and members", "guests": "Registered guests only", "reg_members": "Registered members only", "vip": "VIP only", "groups": "Only chosen categories"}
NO_END = date(2037, 12, 31)  # the last day a Hikvision device knows
STATUS = {"on_hold": "Member is on hold", "left": "Member has left", "pending": "New membership is waiting for approval", "refused": "Membership was not approved"}


@dataclass
class Verdict:
    allowed: bool
    reason: str
    until: date | None = None  # last day allowed, when allowed
    manual: bool = False


def member_verdict(status: str, manual, paid_to: date | None, grace: int, today: date) -> Verdict:
    if status != "active":
        return Verdict(False, STATUS.get(status, "Member has left"))
    end = paid_to + timedelta(days=grace) if paid_to else None
    if manual and manual.until >= today:
        if manual.allow:
            return Verdict(True, "Manually allowed", max(manual.until, end or manual.until), True)
        return Verdict(False, "Manually blocked", None, True)
    if end is None:
        return Verdict(False, "No membership subscription")
    return Verdict(True, "OK", end) if today <= end else Verdict(False, "Dues pending")


def birthday(dob: date, age: int) -> date:
    try:
        return dob.replace(year=dob.year + age)
    except ValueError:  # born on 29 February
        return date(dob.year + age, 3, 1)


def family_verdict(f: m.FamilyMember, manual, status: str, member: Verdict, today: date, age: int = CHILD_AGE) -> Verdict:
    if not f.active:
        return Verdict(False, "Card cancelled")
    limit = None
    if f.relation == "child" and not f.exception_reason:
        if f.date_of_birth is None:
            return Verdict(False, "Date of birth is missing")
        limit = birthday(f.date_of_birth, age + 1) - timedelta(days=1)
        if today > limit:
            return Verdict(False, f"Child is over {age}")
    if status != "active":
        return member
    out = Verdict(member.allowed, "Member is manually blocked" if member.reason == "Manually blocked" else "OK" if member.allowed else member.reason,
                  member.until)  # "manual" marks only what staff set for this person
    if manual and manual.until >= today:
        if not manual.allow:
            return Verdict(False, "Manually blocked", None, True)
        out = Verdict(True, "Manually allowed", max(manual.until, member.until or manual.until), True)
    if out.allowed and limit:
        out = Verdict(True, out.reason, min(out.until, limit), out.manual)
    return out


def clean_plate(text) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(text or "").upper())[:20]


def plates_of(extra: dict | None) -> list[str]:
    return split_plates((extra or {}).get("vehicles"))


def split_plates(text) -> list[str]:
    return list(dict.fromkeys(p for p in map(clean_plate, re.split(r"[,;/\n]", str(text or ""))) if p))


def person_verdict(x: m.AccessPerson, today: date) -> Verdict:
    """Staff, guests who stay at BKS, and others added by hand."""
    if not x.active:
        return Verdict(False, "Access is stopped")
    if x.start > today:
        return Verdict(False, f"Access starts on {x.start:%d/%m/%Y}")
    if x.end and x.end < today:
        return Verdict(False, f"Access ended on {x.end:%d/%m/%Y}")
    return Verdict(True, "OK", x.end or NO_END)


def person_stop(x: m.AccessPerson, mode: str, groups: list[int], vip_: int | None) -> str | None:
    """Why the entry mode stops this person, or nothing."""
    mine = set(x.groups or [])
    if x.always or mode in ("open", "members", "guests_members") or mode == "vip" and vip_ in mine or mode == "groups" and mine & set(groups):
        return None
    return "VIP only" if mode == "vip" else "Not in the categories for this gate" if mode == "groups" else "Not registered for this event"


def grace_days(s: Session) -> int:
    row = s.get(m.Setting, "grace_days")
    return int(row.value) if row else 0


def everyone(s: Session, today: date, member_id: int | None = None, only: list[int] | None = None) -> list[dict]:
    """One row for each member and family member, worked out with a few queries whatever the number of members."""
    grace, row = grace_days(s), s.get(m.Setting, "child_age")
    age = int(row.value) if row else CHILD_AGE
    paid = paid_dates(s, member_id)
    manual = {o.member_id: o for o in s.scalars(select(m.AccessOverride))}
    fam_manual = {o.family_id: o for o in s.scalars(select(m.FamilyOverride))}
    cards = {i: (code, chip) for i, code, chip in s.execute(select(m.MemberCard.member_id, m.MemberCard.code, m.MemberCard.chip))}
    q = select(m.Member.id, m.Member.member_number, m.Member.name, m.Member.status, m.Member.mobile, m.Member.extra, m.Member.vip, m.Member.groups).order_by(m.Member.name)
    fq = select(m.FamilyMember).where(m.FamilyMember.active)
    if member_id is not None:
        q, fq = q.where(m.Member.id == member_id), fq.where(m.FamilyMember.member_id == member_id)
    if only is not None:  # a search: read only these members
        q, fq = q.where(m.Member.id.in_(only)), fq.where(m.FamilyMember.member_id.in_(only))
    family: dict[int, list] = {}
    for f in s.scalars(fq):
        family.setdefault(f.member_id, []).append(f)
    out, vip_ = [], vip_id(s)
    for r in s.execute(q):
        v = member_verdict(r.status, manual.get(r.id), paid.get(r.id), grace, today)
        base = {"member_id": r.id, "member_number": r.member_number, "status": r.status, "mobile": r.mobile, "paid_up_to": paid.get(r.id), "vip": r.vip, "groups": of(r.vip, r.groups, vip_)}
        plates = plates_of(r.extra)
        out.append({**base, "id": f"M{r.id}", "family_id": None, "name": r.name, "relation": "member", "number": r.member_number, "code": cards.get(r.id, (None, None))[0], "chip": cards.get(r.id, (None, None))[1],
                    "plates": plates, "verdict": v, "manual": manual.get(r.id)})
        for f in family.get(r.id, []):
            out.append({**base, "id": f"F{f.id}", "family_id": f.id, "name": f.name, "relation": f.relation, "number": number_of(r.member_number, f.digit), "code": f.code, "chip": f.chip, "plates": [],
                        "verdict": family_verdict(f, fam_manual.get(f.id), r.status, v, today, age), "manual": fam_manual.get(f.id)})
    return out


def registered(s: Session, day: date, event_id: int | None = None) -> list[tuple[m.EventPass, m.Event]]:
    """Issued passes that work on this day, for one event or for all."""
    q = select(m.EventPass, m.Event).join(m.Event, m.Event.id == m.EventPass.event_id).where(m.EventPass.status == "issued", m.Event.cancelled.is_(False), m.Event.day <= day, m.Event.end_day >= day)
    return s.execute(q.where(m.Event.id == event_id) if event_id else q).all()


def gate_list(s: Session, today: date, mode: str = "members", event_id: int | None = None, rows: list[dict] | None = None,
              groups: list[int] | None = None) -> tuple[list[dict], dict[str, dict]]:
    """What a door holds in its entry mode: people with a card who may enter, and number plates."""
    people, plates, chosen, vip_ = [], {}, set(groups or []), vip_id(s)
    passes = {p.id: (p, e) for d in (today, today + timedelta(days=1)) for p, e in registered(s, d, event_id) if mode not in ("vip", "groups") or p.vip and (mode == "vip" or vip_ in chosen)}
    members = {p.member_id for p, e in passes.values() if p.member_id}
    for p in (everyone(s, today) if rows is None else rows) if mode != "guests" or members else []:
        v = p["verdict"]
        if not v.allowed or mode in ("guests", "reg_members") and p["member_id"] not in members or (mode == "vip" and not p["vip"] or mode == "groups" and not chosen & set(p["groups"])) and p["member_id"] not in members:
            continue
        end = str(v.until)
        if mode in ("guests", "reg_members") or mode == "vip" and not p["vip"] or mode == "groups" and not chosen & set(p["groups"]):  # only until the event is over
            end = min(end, max(str(e.end_day) for q, e in passes.values() if q.member_id == p["member_id"]))
        if p["code"] and len(p["code"]) <= CARD_MAX:
            people.append({"id": p["id"], "name": p["name"][:32], "card": p["code"], "chip": p["chip"], "begin": "2020-01-01", "end": end, "times": 0})
        for plate in p["plates"]:
            if plate not in plates or plates[plate]["end"] < end:
                plates[plate] = {"end": end, "who": f"{p['member_number']} {p['name']}"[:200], "member_id": p["member_id"]}
    for p, e in passes.values() if mode != "members" else []:
        if mode == "reg_members" and not p.member_id:
            continue
        if len(p.code) <= CARD_MAX and (e.reentry or not p.used):
            people.append({"id": f"E{p.id}", "name": p.name[:32], "card": p.code, "begin": str(e.day), "end": str(e.end_day), "times": 0 if e.reentry else p.persons})
    for x in s.scalars(select(m.AccessPerson).where(m.AccessPerson.active, m.AccessPerson.start <= today + timedelta(days=1))):
        if x.end and x.end < today or person_stop(x, mode, groups or [], vip_):
            continue
        end = str(x.end or NO_END)
        people.append({"id": f"S{x.id}", "name": x.name[:32], "card": x.code, "chip": x.chip, "begin": str(x.start), "end": end, "times": 0})
        for plate in split_plates(x.plates) if x.start <= today else []:
            if plate not in plates or plates[plate]["end"] < end:
                plates[plate] = {"end": end, "who": x.name[:200], "member_id": None}
    return people, plates
