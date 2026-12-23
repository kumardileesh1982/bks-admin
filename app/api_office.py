"""Dashboard, dues list, waive off requests, general settings, roles and the activity log."""
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from . import models as m
from .api_access import _log_query, _utc, excel
from .api_billing import accrue_contracts, bills_for
from .api_desks import unsettled
from .api_library import _setting
from .api_members import get_member, today
from .auth import current_user, require, require_any
from .billing import VAT_RATE, money
from .deps import get_db
from .permissions import PERMS, ROLES, WORDS, allowed
from .reports import dues
from .services import (BillingError, accrue, approve_waiver, audit, balance, paid_up_to, reject_waiver, request_waiver, unpaid_periods)

router = APIRouter()

# ---- settings ------------------------------------------------------------
SETTINGS = {  # key: (label, default, lowest, highest)
    "grace_days": ("Grace days at the gate after the paid-up-to date", "0", 0, 365),
    "library_days": ("Library: days a book can be kept", "14", 1, 365),
    "library_limit": ("Library: books one person can hold", "3", 1, 50),
    "library_deposit": ("Library: guest deposit (BD)", "25.000", 0, 1000),
    "vehicle_limit": ("Vehicles for each member", "3", 1, 20),
    "event_all_venues": ("Events: allow only one event at a time in all venues together (0 = check each venue separately)", "1", 0, 1),
    "waiver_large_months": ("Waive off: more months than this also needs the President", "6", 1, 120),
}


@router.get("/settings/general")
def settings(user: m.User = Depends(require("users.manage")), s: Session = Depends(get_db)):
    return [{"key": k, "label": label, "value": _setting(s, k, default)} for k, (label, default, _, _) in SETTINGS.items()]


@router.put("/settings/general")
def save_settings(body: dict[str, str], user: m.User = Depends(require("users.manage")), s: Session = Depends(get_db)):
    before, after = {}, {}
    for k, text in body.items():
        if k not in SETTINGS:
            raise HTTPException(422, "Unknown setting")
        label, default, low, high = SETTINGS[k]
        try:
            v = Decimal(text.strip())
            ok = v.is_finite() and low <= v <= high and (k == "library_deposit" or v == int(v))
        except InvalidOperation:
            ok = False
        if not ok:
            raise HTTPException(422, f"{label}: enter a number from {low} to {high}")
        new = f"{v:.3f}" if k == "library_deposit" else str(int(v))
        old = _setting(s, k, default)
        if new != old:
            before[k], after[k] = old, new
            s.merge(m.Setting(key=k, value=new))
    if after:
        audit(s, user.username, "system", 0, "settings", before=before, after=after)
    s.commit()
    return {"changed": sorted(after)}


# ---- dashboard -----------------------------------------------------------
CARDS = {  # code: (title, permissions that may see it)
    "collection": ("Collected today", ("payments.receive", "reports.view")),
    "dues": ("Membership dues", ("payments.receive", "reports.view", "members.edit")),
    "badminton": ("Badminton dues", ("badminton.view", "payments.receive", "reports.view")),
    "members": ("Members", ("members.view",)),
    "waivers": ("Waive off waiting", ("waiver.approve", "waiver.request")),
    "invoices": ("Invoices and sponsorships due", ("billing.view",)),
    "problems": ("Problems reported by members", ("problems.answer",)),
    "desks": ("Desks not settled", ("desks.receive", "reports.view")),
    "events": ("Next events", ("events.manage", "events.view")),
    "access": ("Gate today", ("access.view",)),
    "library": ("Library", ("library.use",)),
    "activity": ("Last activity", ("payments.receive", "members.edit", "library.use")),
}


def _off(s: Session, role: str) -> set[str]:
    return set(filter(None, _setting(s, f"dash_off:{role}", "").split(",")))


def _may(role: str, code: str) -> bool:
    return any(allowed(role, p) for p in CARDS[code][1])


@router.get("/dashboard")
def dashboard(user: m.User = Depends(current_user), s: Session = Depends(get_db)):
    role = user.role
    if user.must_change_password:
        raise HTTPException(403, "Change your password first")
    off, day, out = _off(s, role), today(), []
    show = [c for c in CARDS if _may(role, c) and c not in off]
    owed = dues(s, day, day) if {"dues", "badminton"} & set(show) else []
    for code in show:
        card = {"code": code, "title": CARDS[code][0], "rows": [], "link": None, "big": None}
        if code == "collection":
            rows = s.execute(select(m.Payment.method, func.sum(m.Payment.amount)).where(m.Payment.paid_on == day, m.Payment.kind != "desk").group_by(m.Payment.method)).all()
            card.update(big=f"BD {sum((money(v) for _, v in rows), Decimal(0)):.3f}", rows=[[k, f"BD {money(v):.3f}"] for k, v in sorted(rows)], link="#/collection")
        elif code in ("dues", "badminton"):
            mine = [x for x in owed if (x["code"] == "badminton") == (code == "badminton")]
            card.update(big=f"BD {sum((x['due'] for x in mine), Decimal(0)):.3f}", link="#/dues" + ("/badminton" if code == "badminton" else ""),
                        rows=[["People with dues", str(len({x["member_number"] for x in mine}))], ["3 months or more", str(sum(x["months"] >= 3 for x in mine))]])
        elif code == "members":
            n = dict(s.execute(select(m.Member.status, func.count()).group_by(m.Member.status)).all())
            card.update(big=str(n.get("active", 0)), rows=[["On hold", str(n.get("on_hold", 0))], ["Left", str(n.get("left", 0))]], link="#/members")
        elif code == "waivers":
            card.update(big=str(s.scalar(select(func.count()).select_from(m.Waiver).where(m.Waiver.status == "pending"))), link="#/waivers")
        elif code == "invoices":
            accrue_contracts(s, day)
            s.commit()
            rows = [b for b in bills_for(s, m.Bill.cancelled.is_(False), limit=20000) if Decimal(b["balance"]) > 0]
            total = lambda r: f"BD {sum((Decimal(b['balance']) for b in r), Decimal(0)):.3f}"
            card.update(big=total(rows), link="#/invoices", rows=[["Overdue", total([b for b in rows if b["state"] == "overdue"])],
                        ["Not invoiced yet", total([b for b in rows if not b["number"]])]])
        elif code == "problems":
            card.update(big=str(s.scalar(select(func.count()).select_from(m.Problem).where(m.Problem.answer.is_(None)))), link="#/messages/problems")
        elif code == "desks":
            open_, names = unsettled(s), dict(s.execute(select(m.Desk.id, m.Desk.name)).all())
            each = {names[k]: sum(v.values(), Decimal(0)) for k, v in open_.items()}
            card.update(big=f"BD {sum(each.values(), Decimal(0)):.3f}", rows=[[k, f"BD {v:.3f}"] for k, v in each.items()], link="#/desks" if allowed(role, "desks.receive") else None)
        elif code == "events":
            card.update(link="#/events", rows=[[e.name, f"{e.day:%d/%m}" + (f", {e.starts}" if e.starts else "")] for e in s.scalars(
                select(m.Event).where(m.Event.day >= day, m.Event.cancelled.is_(False)).order_by(m.Event.day, m.Event.starts).limit(4))])
        elif code == "access":
            sub = _log_query(day, day, "", "", None).where(m.AccessLog.source != "test").order_by(None).subquery()
            n = dict(s.execute(select(sub.c.allowed, func.count()).group_by(sub.c.allowed)).all())
            card.update(big=str(n.get(True, 0)), rows=[["Entries allowed", str(n.get(True, 0))], ["Refused", str(n.get(False, 0))]], link="#/access/log")
        elif code == "library":
            count = lambda *w: s.scalar(select(func.count()).select_from(m.Loan).where(m.Loan.returned_on.is_(None), *w))
            guests = s.execute(select(func.count(), func.sum(m.LibraryGuest.deposit)).where(m.LibraryGuest.refunded_on.is_(None))).one()
            card.update(big=str(count()), link="#/library", rows=[["Books out", str(count())], ["Overdue", str(count(m.Loan.due_on < day))],
                        ["Guest deposits held", f"BD {money(guests[1] or 0):.3f} ({guests[0]})"]])
        elif code == "activity":
            kinds = [e for e, p in (("payment", "payments.receive"), ("member", "members.edit"), ("book", "library.use")) if allowed(role, p)]
            rows = s.scalars(select(m.AuditLog).where(m.AuditLog.entity.in_(kinds)).order_by(m.AuditLog.id.desc()).limit(5))
            card["rows"] = [[f"{x.entity} {x.action}".replace("_", " "), x.who, _utc(x.at)] for x in rows]
        out.append(card)
    return out


@router.get("/settings/dashboard")
def dashboard_settings(user: m.User = Depends(require("users.manage")), s: Session = Depends(get_db)):
    return [{"role": r, "cards": [{"code": c, "title": CARDS[c][0], "on": c not in _off(s, r)} for c in CARDS if _may(r, c)]}
            for r in PERMS if any(_may(r, c) for c in CARDS)]


class Cards(BaseModel):
    role: str
    off: list[str]


@router.put("/settings/dashboard")
def save_dashboard(body: Cards, user: m.User = Depends(require("users.manage")), s: Session = Depends(get_db)):
    if body.role not in ROLES or not set(body.off) <= set(CARDS):
        raise HTTPException(422, "Unknown role or card")
    s.merge(m.Setting(key=f"dash_off:{body.role}", value=",".join(sorted(set(body.off)))))
    audit(s, user.username, "system", 0, "dashboard", after={"role": body.role, "off": body.off})
    s.commit()
    return {"ok": True}


# ---- dues list -----------------------------------------------------------
def _dues(user: m.User, s: Session, day: date | None, code: str, inactive: bool) -> tuple[date, list[dict]]:
    day = day or today()
    if day > today() + timedelta(days=366):
        raise HTTPException(422, "Choose a date within one year")
    if not any(allowed(user.role, p) for p in ("payments.receive", "reports.view", "members.edit")):
        code = "badminton"  # a badminton login sees only badminton
    return day, dues(s, day, today(), code or None, only_active=not inactive)


SEE_DUES = require_any("payments.receive", "reports.view", "members.edit", "badminton.view")


@router.get("/reports/dues")
def dues_list(day: date | None = None, code: str = "", inactive: bool = False, user: m.User = Depends(SEE_DUES), s: Session = Depends(get_db)):
    day, rows = _dues(user, s, day, code, inactive)
    return {"day": day, "total": f"{sum((x['due'] for x in rows), Decimal(0)):.3f}", "people": len({x["member_number"] for x in rows}),
            "rows": [{**x, "due": f"{x['due']:.3f}"} for x in rows]}


@router.get("/reports/dues.xlsx")
def dues_file(day: date | None = None, code: str = "", inactive: bool = False, user: m.User = Depends(SEE_DUES), s: Session = Depends(get_db)):
    day, rows = _dues(user, s, day, code, inactive)
    audit(s, user.username, "system", 0, "export_dues", after={"day": str(day), "rows": len(rows)})
    s.commit()
    return excel(["Member number", "Old number", "Name", "Mobile", "Email", "Status", "Subscription", "Paid up to", "Months due", "Amount due (BD)"],
                 [[x["member_number"], x["old_member_number"], x["name"], x["mobile"], x["email"], x["status"], x["subscription"], x["paid_up_to"],
                   x["months"], float(x["due"])] for x in rows])


@router.get("/badminton/players")
def players(user: m.User = Depends(require_any("badminton.view", "reports.view", "payments.receive")), s: Session = Depends(get_db)):
    rows = []
    for sub in s.scalars(select(m.MemberSubscription).join(m.SubscriptionType).where(m.SubscriptionType.code == "badminton")):
        accrue(s, sub, today())
        rows.append({"member_number": sub.member.member_number, "player": sub.person or sub.member.name, "member": sub.member.name,
                     "mobile": sub.member.mobile, "status": sub.member.status, "paid_up_to": paid_up_to(sub)})
    s.commit()
    return sorted(rows, key=lambda x: x["player"])


# ---- waive offs ----------------------------------------------------------
@router.get("/members/{member_number}/waivable")
def waivable(member_number: str, user: m.User = Depends(require("waiver.request")), s: Session = Depends(get_db)):
    member = get_member(s, member_number)
    out = []
    for sub in member.subscriptions:
        accrue(s, sub, today())
        out.append({"id": sub.id, "name": sub.label, "periods": [{"id": p.id, "start": p.start_date, "end": p.end_date, "balance": str(balance(p)),
                                                                  "charges": [{"name": x.charge_name, "amount": str(x.amount)} for x in p.lines if not x.waived]}
                                                                 for p in unpaid_periods(sub) if p.start_date <= today()]})
    s.commit()
    return {"name": member.name, "subscriptions": out}


class WaiverIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    kind: Literal["months", "charges", "restart"]
    charges: list[str] = Field([], max_length=30)
    period_ids: list[int] = Field([], max_length=600)
    subscription_id: int | None = None
    restart_date: date | None = None
    reason: str = Field(min_length=3, max_length=300)
    committee_ref: str = Field(min_length=2, max_length=200)


@router.post("/members/{member_number}/waivers", status_code=201)
def add_waiver(member_number: str, body: WaiverIn, user: m.User = Depends(require("waiver.request")), s: Session = Depends(get_db)):
    member = get_member(s, member_number)
    restart = None
    if body.kind == "restart":
        sub = s.get(m.MemberSubscription, body.subscription_id or 0)
        if sub is None or body.restart_date is None:
            raise HTTPException(422, "Choose the subscription and the restart date")
        accrue(s, sub, today())
        restart = (sub, body.restart_date)
    try:
        w = request_waiver(s, member, body.period_ids, body.reason, body.committee_ref, user.username,
                           large_months=int(_setting(s, "waiver_large_months", "6")), restart=restart,
                           charges=sorted(set(body.charges)) if body.kind == "charges" else None)
    except BillingError as e:
        s.rollback()
        raise HTTPException(409, str(e))
    s.commit()
    return {"id": w.id, "large": w.large}


def _waived_amount(w: m.Waiver, p: m.Period) -> Decimal:
    if w.kind != "charges":
        return balance(p)
    part = sum((x.amount for x in p.lines if not x.waived and x.charge_name in w.charges), Decimal(0))
    return money(part + part * VAT_RATE)


@router.get("/waivers")
def waivers(status: Literal["pending", "approved", "rejected"] = "pending", user: m.User = Depends(require_any("waiver.request", "waiver.approve")),
            s: Session = Depends(get_db)):
    out = []
    for w in s.scalars(select(m.Waiver).where(m.Waiver.status == status).order_by(m.Waiver.id.desc()).limit(100)):
        member = s.get(m.Member, w.member_id)
        periods = [p for p in (s.get(m.Period, i) for i in w.period_ids) if p]
        sub = s.get(m.MemberSubscription, w.subscription_id) if w.subscription_id else None
        out.append({"id": w.id, "member_number": member.member_number, "name": member.name, "kind": w.kind, "charges": w.charges, "restart_date": w.restart_date,
                    "subscription": sub.label if sub else None, "reason": w.reason, "committee_ref": w.committee_ref, "requested_by": w.requested_by,
                    "large": w.large, "note": w.decided_note, "months": len(w.period_ids), "amount": f"{sum((_waived_amount(w, p) for p in periods), Decimal(0)):.3f}",
                    "from": min((p.start_date for p in periods), default=None), "to": max((p.end_date for p in periods), default=None),
                    "approvals": [{"who": a.approver, "role": a.role} for a in w.approvals], "mine": w.requested_by == user.username})
    return out


class Decision(BaseModel):
    note: str = Field("", max_length=300)


@router.post("/waivers/{waiver_id}/{action}")
def decide(waiver_id: int, action: Literal["approve", "reject"], body: Decision, user: m.User = Depends(require("waiver.approve")),
           s: Session = Depends(get_db)):
    w = s.scalar(select(m.Waiver).where(m.Waiver.id == waiver_id).with_for_update())
    if w is None:
        raise HTTPException(404, "Not found")
    try:
        if action == "approve":
            approve_waiver(s, w, user.username, user.role)
        else:
            if len(body.note.strip()) < 3:
                raise BillingError("Write why the request is refused")
            reject_waiver(s, w, user.username, user.role, body.note.strip())
    except BillingError as e:
        s.rollback()
        raise HTTPException(409, str(e))
    s.commit()
    return {"status": w.status}


# ---- roles and activity log ----------------------------------------------
@router.get("/roles")
def roles(user: m.User = Depends(require("users.manage"))):
    return [{"role": r, "can": ["Everything"] if "*" in p else [WORDS[x] for x in WORDS if x in p]} for r, p in PERMS.items()]


@router.get("/audit")
def activity(q: str = "", before_id: int | None = None, user: m.User = Depends(require("users.manage")), s: Session = Depends(get_db)):
    stmt = select(m.AuditLog).order_by(m.AuditLog.id.desc()).limit(100)
    if q.strip():
        like = f"%{q.strip()}%"
        mid = s.scalar(select(m.Member.id).where(m.Member.member_number == q.strip()))
        cond = [m.AuditLog.who.ilike(like), m.AuditLog.action.ilike(like), m.AuditLog.entity.ilike(like)]
        if mid:
            cond.append((m.AuditLog.entity == "member") & (m.AuditLog.entity_id == str(mid)))
        stmt = stmt.where(or_(*cond))
    if before_id:
        stmt = stmt.where(m.AuditLog.id < before_id)
    return [{"id": x.id, "at": _utc(x.at), "who": x.who, "entity": x.entity, "entity_id": x.entity_id, "action": x.action,
             "before": x.before, "after": x.after} for x in s.scalars(stmt)]
