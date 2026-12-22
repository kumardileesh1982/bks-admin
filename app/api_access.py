"""Access rules, grace days, member card QR, event passes and the gate check."""
import io
import secrets
from datetime import date, timedelta

import segno
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import models as m
from .api_family import card_allowed
from .api_photos import data_url
from .api_members import get_member, today
from .auth import require
from .deps import get_db
from .services import audit, paid_up_to

router = APIRouter()


def grace(s: Session) -> int:
    row = s.get(m.Setting, "grace_days")
    return int(row.value) if row else 0


def decide(s: Session, member: m.Member) -> tuple[bool, str]:
    o = s.get(m.AccessOverride, member.id)
    if o and o.until >= today():
        return o.allow, "Manually allowed" if o.allow else "Manually blocked"
    if member.status != "active":
        return False, "Member is " + member.status.replace("_", " ")
    sub = next((x for x in member.subscriptions if x.type.code == "membership" and not x.person), None)
    if sub is None:
        return False, "No membership subscription"
    # paid_up_to + 1 is the first unpaid day; grace days are free after it starts
    return (True, "OK") if today() <= paid_up_to(sub) + timedelta(days=grace(s)) else (False, "Dues pending")


def _qr(text: str) -> Response:
    out = io.BytesIO()
    segno.make(text).save(out, kind="svg", scale=8)
    return Response(out.getvalue(), media_type="image/svg+xml")


class Grace(BaseModel):
    days: int = Field(ge=0, le=365)


class Override(BaseModel):
    member_number: str
    allow: bool
    until: date
    reason: str = Field(min_length=3, max_length=300)


class Code(BaseModel):
    code: str = Field(max_length=60)


@router.get("/access")
def overview(user: m.User = Depends(require("members.view")), s: Session = Depends(get_db)):
    log = s.scalars(select(m.AccessLog).order_by(m.AccessLog.id.desc()).limit(30))
    manual = s.execute(select(m.AccessOverride, m.Member).join(m.Member, m.Member.id == m.AccessOverride.member_id)
                       .where(m.AccessOverride.until >= today())).all()
    return {"grace_days": grace(s),
            "log": [{"at": x.at, "who": x.who, "allowed": x.allowed, "reason": x.reason} for x in log],
            "manual": [{"member_number": mem.member_number, "name": mem.name, "allow": o.allow, "until": o.until,
                        "reason": o.reason} for o, mem in manual]}


@router.put("/access/grace")
def set_grace(body: Grace, user: m.User = Depends(require("access.manage")), s: Session = Depends(get_db)):
    s.merge(m.Setting(key="grace_days", value=str(body.days)))
    audit(s, user.username, "system", 0, "grace_days", after={"days": body.days})
    s.commit()
    return {"grace_days": body.days}


@router.post("/access/override")
def override(body: Override, user: m.User = Depends(require("access.manage")), s: Session = Depends(get_db)):
    member = get_member(s, body.member_number)
    s.merge(m.AccessOverride(member_id=member.id, allow=body.allow, until=body.until, reason=body.reason))
    audit(s, user.username, "member", member.id, "access_override",
          after={"allow": body.allow, "until": str(body.until), "reason": body.reason})
    s.commit()
    return {"ok": True}


@router.get("/members/{member_number}/card.svg")
def card(member_number: str, new: bool = False, user: m.User = Depends(require("members.edit")), s: Session = Depends(get_db)):
    member = get_member(s, member_number)
    row = s.get(m.MemberCard, member.id)
    if row is None or new:
        row = s.merge(m.MemberCard(member_id=member.id, code="M" + secrets.token_hex(12)))
        audit(s, user.username, "member", member.id, "card_issued")
        s.commit()
    return _qr(row.code)


@router.post("/access/check")
def check(body: Code, user: m.User = Depends(require("members.view")), s: Session = Depends(get_db)):
    code = body.code.strip()
    card_ = s.scalar(select(m.MemberCard).where(m.MemberCard.code == code))
    p = s.scalar(select(m.EventPass).where(m.EventPass.code == code).with_for_update())
    fam = s.scalar(select(m.FamilyMember).where(m.FamilyMember.code == code))
    who, ok, reason, photo = "Unknown", False, "QR not recognised", None
    if fam:
        member = s.get(m.Member, fam.member_id)
        photo = data_url(s, member.id, f"f{fam.id}")
        ok, reason = card_allowed(fam)
        if ok:  # family entry also follows the member's status and dues
            ok, reason = decide(s, member)
        who = f"{fam.name} ({fam.relation} of {member.member_number})"[:200]
    elif card_:
        member = s.get(m.Member, card_.member_id)
        photo = data_url(s, member.id, "member")
        who, (ok, reason) = f"{member.member_number} {member.name}"[:200], decide(s, member)
    elif p:
        event = s.get(m.Event, p.event_id)
        who = p.name
        if p.status != "issued":
            reason = "Pass cancelled"
        elif event.day != today():
            reason = "Pass is for another date"
        elif p.used and not event.reentry:
            reason = "Pass already used"
        else:
            ok, reason, p.used = True, f"{event.name}: {p.persons} person(s)"[:100], True
    s.add(m.AccessLog(who=who, allowed=ok, reason=reason))
    s.commit()
    return {"who": who, "allowed": ok, "reason": reason, "photo": photo}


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


def _issue(s: Session, p: m.EventPass):
    event = s.get(m.Event, p.event_id)
    issued = s.scalars(select(m.EventPass.id).where(m.EventPass.event_id == event.id, m.EventPass.status == "issued")).all()
    if len(issued) >= event.pass_limit:
        raise HTTPException(409, "The pass limit for this event is reached")
    p.status, p.code = "issued", p.code or "E" + secrets.token_hex(12)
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
