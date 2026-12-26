"""Dashboard, dues list, waive off requests, general settings, roles and the activity log."""
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from . import models as m
from .api_access import BAHRAIN, _log_query, _utc, excel
from .api_approvals import waiting
from .api_billing import accrue_contracts, bills_for
from .api_desks import unsettled
from .api_events import clock
from .api_library import _setting
from .api_members import get_member, today
from .auth import current_user, require, require_any
from .billing import VAT_RATE, money
from .deps import get_db
from .permissions import PERMS, ROLES, WORDS, allowed, desk_items
from .reports import dues
from .services import (BillingError, accrue, approve_waiver, audit, balance, paid_up_to, reject_waiver, request_waiver, unpaid_periods)

router = APIRouter()

# ---- settings ------------------------------------------------------------
SETTINGS = {  # key: (label, default, lowest, highest)
    "grace_days": ("Grace days at the gate after the paid-up-to date", "0", 0, 365),
    "child_age": ("Highest age of a child in the family list. The card stops after this age", "25", 1, 60),
    "library_days": ("Library: days a book can be kept", "14", 1, 365),
    "library_limit": ("Library: books one person can hold", "3", 1, 50),
    "library_deposit": ("Library: guest deposit (BD)", "25.000", 0, 1000),
    "vehicle_limit": ("Vehicles for each member", "3", 1, 20),
    "event_all_venues": ("Events: allow only one event at a time in all venues together (0 = check each venue separately)", "1", 0, 1),
    "app_receipts_from": ("Member app: show receipts from this date", "2027-01-01", None, None),
    "approve_vouchers": ("Payment vouchers need approval from another person (1 = yes, 0 = no)", "1", 0, 1),
    "approve_members": ("New members need approval from another person. Members added by a full admin do not (1 = yes, 0 = no)", "1", 0, 1),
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
        if low is None:  # a date
            try:
                new = str(date.fromisoformat(text.strip()))
            except ValueError:
                raise HTTPException(422, f"{label}: choose a date")
            if new != (old := _setting(s, k, default)):
                before[k], after[k] = old, new
                s.merge(m.Setting(key=k, value=new))
            continue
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
    "approvals": ("Waiting for approval", ("vouchers.approve", "members.approve", "vouchers.create", "members.edit", "payments.approve", "members.requests")),
    "dues": ("Membership dues", ("payments.receive", "reports.view", "members.edit")),
    "badminton": ("Badminton dues", ("badminton.view", "payments.receive", "reports.view")),
    "members": ("Members", ("members.view",)),
    "waivers": ("Waive off waiting", ("waiver.approve", "waiver.approve_large", "waiver.request")),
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


def _may(who, code: str) -> bool:
    return any(allowed(who, p) for p in CARDS[code][1])


def _entries(s: Session, day: date) -> list[list]:
    """People let in on each of the last 7 days."""
    count = dict.fromkeys((day - timedelta(days=i) for i in range(6, -1, -1)), 0)
    hour = func.date_trunc("hour", m.AccessLog.at) if s.get_bind().dialect.name == "postgresql" else func.strftime("%Y-%m-%d %H:00:00", m.AccessLog.at)
    q = _log_query(day - timedelta(days=6), day, "", "allowed", None).where(m.AccessLog.source != "test").order_by(None).with_only_columns(hour, func.count()).group_by(hour)
    for at, n in s.execute(q):  # counted by the hour in the database, then put on the Bahrain day
        at = datetime.fromisoformat(at) if isinstance(at, str) else at
        d = _utc(at).astimezone(BAHRAIN).date()
        if d in count:
            count[d] += n
    return [[f"{d:%a}", n, f"{d:%d/%m}"] for d, n in count.items()]


@router.get("/dashboard")
def dashboard(user: m.User = Depends(current_user), s: Session = Depends(get_db)):
    role = user.role
    if user.must_change_password:
        raise HTTPException(403, "Change your password first")
    off, day, out = _off(s, role) if user.cards_off is None else set(user.cards_off), today(), []
    show = [c for c in CARDS if _may(user, c) and c not in off]
    owed = dues(s, day, day) if {"dues", "badminton"} & set(show) else []
    for code in show:
        card = {"code": code, "title": CARDS[code][0], "rows": [], "link": None, "big": None}
        if code in ("dues", "badminton"):
            mine = [x for x in owed if (x["code"] == "badminton") == (code == "badminton")]
            card.update(big=f"BD {sum((x['due'] for x in mine), Decimal(0)):.3f}", link="#/dues" + ("/badminton" if code == "badminton" else ""),
                        rows=[["People with dues", str(len({x["member_number"] for x in mine}))], ["3 months or more", str(sum(x["months"] >= 3 for x in mine))]],
                        parts=[["1 to 2 months", sum(x["months"] < 3 for x in mine)], ["3 to 5", sum(3 <= x["months"] < 6 for x in mine)], ["6 or more", sum(x["months"] >= 6 for x in mine)]])
        elif code == "members":
            n = dict(s.execute(select(m.Member.status, func.count()).group_by(m.Member.status)).all())
            card.update(big=str(n.get("active", 0)), rows=[["On hold", str(n.get("on_hold", 0))], ["Left", str(n.get("left", 0))]], link="#/members")
            card["parts"] = [["Active", n.get("active", 0)], ["On hold", n.get("on_hold", 0)], ["Left", n.get("left", 0)]]
            if n.get("pending"):
                card["rows"].insert(0, ["Waiting for approval", str(n["pending"])])
        elif code == "approvals":
            count = dict(s.execute(select(m.Approval.kind, func.count()).where(m.Approval.status == "pending").group_by(m.Approval.kind)).all())
            see = [(k, t) for k, t, p in (("member", "New members", ("members.approve", "members.edit")), ("voucher", "Payment vouchers", ("vouchers.approve", "vouchers.create")), ("payment", "BenefitPay from the app", ("payments.approve",)), ("request", "Requests from the app", ("members.requests",))) if any(allowed(user, x) for x in p)]
            card.update(big=str(sum(count.get(k, 0) for k, _ in see)), rows=[[t, str(count.get(k, 0))] for k, t in see] + [["For you to decide", str(waiting(s, user))]], link="#/approvals")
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
            each = {names[k]: sum(v.values(), Decimal(0)) for k, v in open_.items() if desk_items(user, k) is not None}
            card.update(big=f"BD {sum(each.values(), Decimal(0)):.3f}", rows=[[k, f"BD {v:.3f}"] for k, v in each.items()], link="#/desks" if allowed(user, "desks.receive") else None)
        elif code == "events":
            card.update(link="#/events", rows=[[e.name, f"{e.day:%d/%m}" + (f", {clock(e.starts)}" if e.starts else "")] for e in s.scalars(
                select(m.Event).where(m.Event.end_day >= day, m.Event.cancelled.is_(False)).order_by(m.Event.day, m.Event.starts).limit(4))])
        elif code == "access":
            sub = _log_query(day, day, "", "", None).where(m.AccessLog.source != "test").order_by(None).subquery()
            n = dict(s.execute(select(sub.c.allowed, func.count()).group_by(sub.c.allowed)).all())
            card.update(big=str(n.get(True, 0)), rows=[["Entries allowed", str(n.get(True, 0))], ["Refused", str(n.get(False, 0))]], link="#/access/log")
            card["bars"] = _entries(s, day)
        elif code == "library":
            count = lambda *w: s.scalar(select(func.count()).select_from(m.Loan).where(m.Loan.returned_on.is_(None), *w))
            guests = s.execute(select(func.count(), func.sum(m.LibraryGuest.deposit)).where(m.LibraryGuest.refunded_on.is_(None))).one()
            card.update(big=str(count()), link="#/library", rows=[["Books out", str(count())], ["Overdue", str(count(m.Loan.due_on < day))],
                        ["Guest deposits held", f"BD {money(guests[1] or 0):.3f} ({guests[0]})"]])
        elif code == "activity":
            kinds = [e for e, p in (("payment", "payments.receive"), ("member", "members.edit"), ("book", "library.use")) if allowed(user, p)]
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
def _dues(user: m.User, s: Session, day: date | None, code: str, inactive: bool, months: int = 0, q: str = "") -> tuple[date, list[dict]]:
    day = day or today()
    if day > today() + timedelta(days=366):
        raise HTTPException(422, "Choose a date within one year")
    if not any(allowed(user, p) for p in ("payments.receive", "reports.view", "members.edit")):
        code = "badminton"  # a badminton login sees only badminton
    rows, q = dues(s, day, today(), code or None, only_active=not inactive), q.strip().lower()
    return day, [x for x in rows if x["months"] >= months and (not q or any(q in str(x[k] or "").lower() for k in ("name", "member_number", "old_member_number", "mobile")))]


SEE_DUES = require_any("payments.receive", "reports.view", "members.edit", "badminton.view")


@router.get("/reports/dues")
def dues_list(day: date | None = None, code: str = "", inactive: bool = False, months: int = 0, q: str = "", user: m.User = Depends(SEE_DUES), s: Session = Depends(get_db)):
    day, rows = _dues(user, s, day, code, inactive, months, q)
    return {"day": day, "total": f"{sum((x['due'] for x in rows), Decimal(0)):.3f}", "people": len({x["member_number"] for x in rows}),
            "total_rows": len(rows),
            "rows": [{**x, "due": f"{x['due']:.3f}"} for x in rows[:300]]}


@router.get("/reports/dues.xlsx")
def dues_file(day: date | None = None, code: str = "", inactive: bool = False, months: int = 0, user: m.User = Depends(SEE_DUES), s: Session = Depends(get_db)):
    day, rows = _dues(user, s, day, code, inactive, months)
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
    approver: str | None = Field(None, max_length=50)  # username
    second: str | None = Field(None, max_length=50)  # username, for a large waive off


def approvers(s: Session) -> list[m.User]:
    return [u for u in s.scalars(select(m.User).where(m.User.active).order_by(m.User.full_name)) if allowed(u, "waiver.approve") or allowed(u, "waiver.approve_large")]


@router.get("/waivers/approvers")
def approver_list(user: m.User = Depends(require("waiver.request")), s: Session = Depends(get_db)):
    return {"large_months": int(_setting(s, "waiver_large_months", "6")), "people": [{"username": u.username, "name": u.full_name, "title": u.title or (u.role if u.role != "custom" else ""), "large": allowed(u, "waiver.approve_large")}
                                                                                    for u in approvers(s) if u.username != user.username]}


def _chosen(s: Session, w: m.Waiver, body: WaiverIn, user: m.User) -> list[str] | None:
    if not body.approver:
        return None
    names = [body.approver] + ([body.second] if w.large and body.second else [])
    people = {u.username: u for u in approvers(s)}
    if any(n not in people or n == user.username for n in names):
        raise BillingError("Choose the approver from the list")
    if w.large and (len(set(names)) < 2 or not any(allowed(people[n], "waiver.approve_large") for n in names)):
        raise BillingError("A large waive off needs two different people, and one of them must be able to give the second approval")
    return names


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
        w.approvers = _chosen(s, w, body, user)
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
def waivers(status: Literal["pending", "approved", "rejected"] = "pending", user: m.User = Depends(require_any("waiver.request", "waiver.approve", "waiver.approve_large")),
            s: Session = Depends(get_db)):
    out, names = [], dict(s.execute(select(m.User.username, m.User.full_name)).all())
    for w in s.scalars(select(m.Waiver).where(m.Waiver.status == status).order_by(m.Waiver.id.desc()).limit(100)):
        member = s.get(m.Member, w.member_id)
        periods = [p for p in (s.get(m.Period, i) for i in w.period_ids) if p]
        sub = s.get(m.MemberSubscription, w.subscription_id) if w.subscription_id else None
        out.append({"id": w.id, "member_number": member.member_number, "name": member.name, "kind": w.kind, "charges": w.charges, "restart_date": w.restart_date,
                    "subscription": sub.label if sub else None, "reason": w.reason, "committee_ref": w.committee_ref, "requested_by": w.requested_by,
                    "large": w.large, "note": w.decided_note, "months": len(w.period_ids), "amount": f"{sum((_waived_amount(w, p) for p in periods), Decimal(0)):.3f}",
                    "from": min((p.start_date for p in periods), default=None), "to": max((p.end_date for p in periods), default=None),
                    "approvals": [{"who": names.get(a.approver, a.approver), "role": a.role} for a in w.approvals], "asked": [names.get(n, n) for n in w.approvers or []], "can": status == "pending" and may_decide(user, w), "mine": w.requested_by == user.username})
    return out


def may_decide(user: m.User, w: m.Waiver) -> bool:
    return (user.username != w.requested_by and user.username not in {a.approver for a in w.approvals} and (user.username in w.approvers if w.approvers else True)
            and (allowed(user, "waiver.approve") or allowed(user, "waiver.approve_large")))


class Decision(BaseModel):
    note: str = Field("", max_length=300)


@router.post("/waivers/{waiver_id}/{action}")
def decide(waiver_id: int, action: Literal["approve", "reject"], body: Decision, user: m.User = Depends(require_any("waiver.approve", "waiver.approve_large")),
           s: Session = Depends(get_db)):
    w = s.scalar(select(m.Waiver).where(m.Waiver.id == waiver_id).with_for_update())
    if w is None:
        raise HTTPException(404, "Not found")
    part = "large" if allowed(user, "waiver.approve_large") else "first"
    try:
        if action == "approve":
            approve_waiver(s, w, user.username, part)
        else:
            if len(body.note.strip()) < 3:
                raise BillingError("Write why the request is refused")
            reject_waiver(s, w, user.username, part, body.note.strip())
    except BillingError as e:
        s.rollback()
        raise HTTPException(409, str(e))
    s.commit()
    return {"status": w.status}


# ---- roles and activity log ----------------------------------------------
@router.get("/roles")
def roles(user: m.User = Depends(require("users.manage"))):
    return [{"role": r, "can": ["Everything"] if "*" in p else [WORDS[x] for x in WORDS if x in p], "perms": sorted(p)} for r, p in PERMS.items() if r != "custom"]


@router.get("/permissions")
def permissions(user: m.User = Depends(require("users.manage"))):
    """What can be ticked for a person, in plain words, and the dashboard cards."""
    return {"perms": [{"code": k, "name": v, "group": next(g for g, keys in GROUPS.items() if k.split(".")[0] in keys)} for k, v in WORDS.items()],
            "cards": [{"code": k, "name": t, "needs": list(p)} for k, (t, p) in CARDS.items()]}


GROUPS = {"Members": ("members", "cards", "messages", "problems", "review", "badminton", "waiver"), "Money": ("payments", "billing", "vouchers", "desks", "tally", "ledgers", "reports"),
          "Library": ("library",), "Events, offers and screens": ("events", "passes", "offers", "displays", "padasala"), "Entry": ("access", "wifi")}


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
