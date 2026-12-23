"""Who may enter, and until when. This is the only place where the rule is written.

The screens, the QR check, the door devices and the number plate cameras all use it:
1. On hold or left: never, for the member and the whole family. A manual allow does not change this.
2. A manual allow or block by staff, until its end date.
3. Otherwise the membership must be paid, counting the grace days.
4. Family follows the member. A child's card also stops at 18, unless an exception was given.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import models as m
from .reports import paid_dates

CARD_MAX = 20  # longest card number a Hikvision reader keeps


@dataclass
class Verdict:
    allowed: bool
    reason: str
    until: date | None = None  # last day allowed, when allowed
    manual: bool = False


def member_verdict(status: str, manual, paid_to: date | None, grace: int, today: date) -> Verdict:
    if status != "active":
        return Verdict(False, "Member is on hold" if status == "on_hold" else "Member has left")
    end = paid_to + timedelta(days=grace) if paid_to else None
    if manual and manual.until >= today:
        if manual.allow:
            return Verdict(True, "Manually allowed", max(manual.until, end or manual.until), True)
        return Verdict(False, "Manually blocked", None, True)
    if end is None:
        return Verdict(False, "No membership subscription")
    return Verdict(True, "OK", end) if today <= end else Verdict(False, "Dues pending")


def eighteenth(dob: date) -> date:
    try:
        return dob.replace(year=dob.year + 18)
    except ValueError:  # born on 29 February
        return date(dob.year + 18, 3, 1)


def family_verdict(f: m.FamilyMember, manual, status: str, member: Verdict, today: date) -> Verdict:
    if not f.active:
        return Verdict(False, "Card cancelled")
    limit = None
    if f.relation == "child" and not f.exception_reason and f.date_of_birth:
        limit = eighteenth(f.date_of_birth) - timedelta(days=1)
        if today > limit:
            return Verdict(False, "Child is 18 or over")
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
    found = (clean_plate(p) for p in re.split(r"[,;/\n]", str((extra or {}).get("vehicles") or "")))
    return list(dict.fromkeys(p for p in found if p))


def grace_days(s: Session) -> int:
    row = s.get(m.Setting, "grace_days")
    return int(row.value) if row else 0


def everyone(s: Session, today: date, member_id: int | None = None) -> list[dict]:
    """One row for each member and family member, worked out with a few queries whatever the number of members."""
    grace = grace_days(s)
    paid = paid_dates(s, member_id)
    manual = {o.member_id: o for o in s.scalars(select(m.AccessOverride))}
    fam_manual = {o.family_id: o for o in s.scalars(select(m.FamilyOverride))}
    cards = dict(s.execute(select(m.MemberCard.member_id, m.MemberCard.code)).all())
    q = select(m.Member.id, m.Member.member_number, m.Member.name, m.Member.status, m.Member.mobile, m.Member.extra).order_by(m.Member.name)
    fq = select(m.FamilyMember).where(m.FamilyMember.active)
    if member_id is not None:
        q, fq = q.where(m.Member.id == member_id), fq.where(m.FamilyMember.member_id == member_id)
    family: dict[int, list] = {}
    for f in s.scalars(fq):
        family.setdefault(f.member_id, []).append(f)
    out = []
    for r in s.execute(q):
        v = member_verdict(r.status, manual.get(r.id), paid.get(r.id), grace, today)
        base = {"member_id": r.id, "member_number": r.member_number, "status": r.status, "mobile": r.mobile, "paid_up_to": paid.get(r.id)}
        plates = plates_of(r.extra)
        out.append({**base, "id": f"M{r.id}", "family_id": None, "name": r.name, "relation": "member", "code": cards.get(r.id),
                    "plates": plates, "verdict": v, "manual": manual.get(r.id)})
        for f in family.get(r.id, []):
            out.append({**base, "id": f"F{f.id}", "family_id": f.id, "name": f.name, "relation": f.relation, "code": f.code, "plates": [],
                        "verdict": family_verdict(f, fam_manual.get(f.id), r.status, v, today), "manual": fam_manual.get(f.id)})
    return out


def gate_list(s: Session, today: date) -> tuple[list[dict], dict[str, dict]]:
    """What the devices hold: people with a card who may enter, and number plates."""
    people, plates = [], {}
    for p in everyone(s, today):
        v = p["verdict"]
        if not v.allowed:
            continue
        if p["code"] and len(p["code"]) <= CARD_MAX:
            people.append({"id": p["id"], "name": p["name"][:32], "card": p["code"], "begin": "2020-01-01", "end": str(v.until), "times": 0})
        for plate in p["plates"]:
            if plate not in plates or plates[plate]["end"] < str(v.until):
                plates[plate] = {"end": str(v.until), "who": f"{p['member_number']} {p['name']}"[:200], "member_id": p["member_id"]}
    rows = s.execute(select(m.EventPass, m.Event).join(m.Event, m.Event.id == m.EventPass.event_id)
                     .where(m.EventPass.status == "issued", m.Event.cancelled.is_(False), m.Event.day.between(today, today + timedelta(days=1)))).all()
    for p, e in rows:
        if len(p.code) <= CARD_MAX and (e.reentry or not p.used):
            people.append({"id": f"E{p.id}", "name": p.name[:32], "card": p.code, "begin": str(e.day), "end": str(e.day),
                           "times": 0 if e.reentry else p.persons})
    return people, plates
