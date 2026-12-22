"""Business rules on top of the database. Every change is written to the audit log."""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import models as m
from .billing import VAT_RATE, ZERO, add_one_month, money


class BillingError(Exception):
    pass


class DuplicatePayment(BillingError):
    pass


def audit(s: Session, who, entity, entity_id, action, before=None, after=None):
    s.add(m.AuditLog(who=who, entity=entity, entity_id=str(entity_id), action=action, before=before, after=after))


def seed_defaults(s: Session):
    """Subscription types and rates from the sample invoices (monthly, before VAT)."""
    if s.scalar(select(m.SubscriptionType)):
        return
    start = date(2000, 1, 1)
    spec = {
        "membership": ("Membership", False, [("Membership Subscription", "1.500", "Subscription"),
                                             ("Building Maintenance", "0.500", "Building Maintenance (Vat)"),
                                             ("Welfare Fund", "0.500", "Members Welfare Fund (Vat)")]),
        "badminton": ("Badminton", True, [("Badminton", "3.000", "Badminton Subscription")]),
    }
    for code, (name, req, charges) in spec.items():
        t = m.SubscriptionType(code=code, name=name, requires_membership=req)
        for i, (cname, rate, ledger) in enumerate(charges):
            c = m.ChargeType(name=cname, tally_ledger=ledger, sort=i)
            c.rates.append(m.ChargeRate(monthly_rate=Decimal(rate), valid_from=start))
            t.charges.append(c)
        s.add(t)
    s.flush()


# ---- periods -------------------------------------------------------------
def _rate_on(charge: m.ChargeType, on: date) -> Decimal:
    valid = [r for r in charge.rates if r.valid_from <= on]
    if not valid:
        raise BillingError(f"No rate for {charge.name} on {on}")
    return max(valid, key=lambda r: r.valid_from).monthly_rate


def period_total(p: m.Period) -> Decimal:
    return money(sum((l.amount for l in p.lines), ZERO) + p.vat)


def balance(p: m.Period) -> Decimal:
    if p.waived:
        return ZERO
    return money(period_total(p) - sum((a.amount for a in p.allocations), ZERO))


def _new_period(s: Session, sub: m.MemberSubscription) -> m.Period:
    start = sub.next_start
    end = add_one_month(start, sub.anchor_day)
    lines = [m.PeriodLine(charge_name=c.name, amount=money(_rate_on(c, start))) for c in sub.type.charges]
    untaxed = money(sum((l.amount for l in lines), ZERO))
    p = m.Period(subscription=sub, start_date=start, end_date=end - timedelta(days=1), vat=money(untaxed * VAT_RATE), lines=lines)
    s.add(p)
    sub.next_start = end
    s.flush()
    return p


def accrue(s: Session, sub: m.MemberSubscription, as_of: date):
    """Create every period that has started by as_of. Safe to call again and again."""
    while sub.next_start <= as_of:
        _new_period(s, sub)


def unpaid_periods(sub: m.MemberSubscription) -> list[m.Period]:
    return sorted((p for p in sub.periods if balance(p) > ZERO), key=lambda p: p.start_date)


def ensure_unpaid_periods(s: Session, sub: m.MemberSubscription, n: int):
    while len(unpaid_periods(sub)) < n:
        _new_period(s, sub)


def paid_up_to(sub: m.MemberSubscription) -> date:
    unpaid = unpaid_periods(sub)
    return (unpaid[0].start_date if unpaid else sub.next_start) - timedelta(days=1)


def outstanding(s: Session, member: m.Member, as_of: date) -> dict:
    by_sub: dict[str, Decimal] = {}
    for sub in member.subscriptions:
        accrue(s, sub, as_of)
        by_sub[sub.key] = money(sum((balance(p) for p in sub.periods if p.start_date <= as_of), ZERO))
    return {"total": money(sum(by_sub.values(), ZERO)), "by_subscription": by_sub}


# ---- members and subscriptions -------------------------------------------
def add_subscription(s: Session, member: m.Member, code: str, next_start: date, who: str, anchor_day: int | None = None,
                     person: str = ""):
    t = s.scalar(select(m.SubscriptionType).where(m.SubscriptionType.code == code))
    if t is None:
        raise BillingError(f"Unknown subscription {code}")
    if t.requires_membership and not any(x.type.code == "membership" and not x.person for x in member.subscriptions):
        raise BillingError(f"{t.name} needs an active Membership")
    sub = m.MemberSubscription(member=member, type=t, person=person, next_start=next_start, anchor_day=anchor_day or next_start.day)
    s.add(sub)
    s.flush()
    audit(s, who, "subscription", sub.id, "add", after={"member": member.member_number, "type": code, "next_start": str(next_start)})
    return sub


def set_member_status(s: Session, member: m.Member, status: str, reason: str, who: str, from_date: date, until_date: date | None = None):
    if status not in ("active", "on_hold", "left"):
        raise BillingError("Status must be active, on_hold or left")
    before = member.status
    member.status = status
    s.add(m.MemberStatusEvent(member_id=member.id, status=status, from_date=from_date, until_date=until_date, reason=reason, created_by=who))
    audit(s, who, "member", member.id, "status", before={"status": before}, after={"status": status, "reason": reason})


def apply_expired_holds(s: Session, today: date) -> int:
    """Put members back to active when a hold has an end date that has passed."""
    n = 0
    for ev in s.scalars(select(m.MemberStatusEvent).where(m.MemberStatusEvent.status == "on_hold")):
        member = s.get(m.Member, ev.member_id)
        if member.status == "on_hold" and ev.until_date and ev.until_date <= today:
            set_member_status(s, member, "active", "Hold ended", "system", today)
            n += 1
    return n


def can_use_services(member: m.Member) -> bool:
    """On hold or left: no login and no service of any kind."""
    return member.status == "active"


def premises_access(member: m.Member, today: date) -> tuple[bool, str]:
    if member.status != "active":
        return False, f"Blocked: {member.status.replace('_', ' ')}"
    if member.access_manual_until and member.access_manual_until >= today:
        return True, f"Manual allow until {member.access_manual_until}"
    mem = next((x for x in member.subscriptions if x.type.code == "membership" and not x.person), None)
    if mem is None:
        return False, "Blocked: no membership"
    upto = paid_up_to(mem)
    if upto >= today:
        return True, "Allowed"
    return False, f"Blocked: paid up to {upto}"


# ---- payments ------------------------------------------------------------
def receive_payment(s: Session, member: m.Member, amount, method: str, paid_on: date, receipt_no: str, who: str,
                    months: int = 1, codes: list[str] | None = None, force: bool = False) -> m.Payment:
    amount = money(amount)
    subs = [x for x in member.subscriptions if codes is None or x.key in codes]
    if not subs:
        raise BillingError("No matching subscription")
    dup = s.scalar(select(m.Payment).where(m.Payment.member_id == member.id, m.Payment.amount == amount,
                                           m.Payment.paid_on == paid_on, m.Payment.method == method,
                                           m.Payment.reverses_id.is_(None)))
    if dup and not force:
        raise DuplicatePayment("Same member, amount, method and day already saved")
    targets: list[m.Period] = []
    for sub in subs:
        ensure_unpaid_periods(s, sub, months)
        targets += unpaid_periods(sub)[:months]
    targets.sort(key=lambda p: (p.start_date, p.id))
    if amount > money(sum((balance(p) for p in targets), ZERO)):
        raise BillingError("The amount is more than the selected months")
    pay = m.Payment(member_id=member.id, amount=amount, method=method, paid_on=paid_on, receipt_no=receipt_no, created_by=who)
    s.add(pay)
    s.flush()
    left = amount
    for p in targets:
        take = min(left, balance(p))
        if take > ZERO:
            a = m.Allocation(payment_id=pay.id, amount=take)
            p.allocations.append(a)
            left = money(left - take)
    s.flush()
    audit(s, who, "payment", pay.id, "receive", after={"member": member.member_number, "amount": str(amount), "method": method})
    return pay


def reverse_payment(s: Session, payment: m.Payment, reason: str, who: str) -> m.Payment:
    if payment.reverses_id or s.scalar(select(m.Payment).where(m.Payment.reverses_id == payment.id)):
        raise BillingError("This payment is already reversed, or is itself a reversal")
    rev = m.Payment(member_id=payment.member_id, amount=-payment.amount, method=payment.method, paid_on=payment.paid_on,
                    receipt_no=payment.receipt_no + "-R", reverses_id=payment.id, reason=reason, created_by=who)
    s.add(rev)
    s.flush()
    for a in list(payment.allocations):
        period = s.get(m.Period, a.period_id)  # keep a reference while adding to it
        period.allocations.append(m.Allocation(payment_id=rev.id, amount=-a.amount))
    s.flush()
    audit(s, who, "payment", payment.id, "reverse", after={"reversal": rev.id, "reason": reason})
    return rev


# ---- waive offs ----------------------------------------------------------
def request_waiver(s: Session, member: m.Member, period_ids: list[int], reason: str, committee_ref: str, who: str,
                   large_months: int = 6) -> m.Waiver:
    mine = {p.id for sub in member.subscriptions for p in sub.periods}
    if not period_ids or not set(period_ids) <= mine:
        raise BillingError("Periods must belong to this member")
    w = m.Waiver(member_id=member.id, reason=reason, committee_ref=committee_ref, requested_by=who,
                 large=len(period_ids) > large_months, period_ids=list(period_ids))
    s.add(w)
    s.flush()
    audit(s, who, "waiver", w.id, "request", after={"periods": len(period_ids), "large": w.large})
    return w


def approve_waiver(s: Session, w: m.Waiver, approver: str, role: str):
    if role not in ("treasurer", "general_secretary", "president"):
        raise BillingError("Only senior roles can approve")
    if approver == w.requested_by:
        raise BillingError("The person who prepared a request cannot approve it")
    if any(a.approver == approver for a in w.approvals):
        raise BillingError("Already approved by this person")
    w.approvals.append(m.WaiverApproval(approver=approver, role=role))
    s.flush()
    roles = {a.role for a in w.approvals}
    senior = bool(roles & {"treasurer", "general_secretary"})
    ok = senior and ("president" in roles) if w.large else bool(roles)
    audit(s, approver, "waiver", w.id, "approve", after={"role": role})
    if ok and w.status != "approved":
        for pid in w.period_ids:
            s.get(m.Period, pid).waived = True
        w.status = "approved"
        audit(s, approver, "waiver", w.id, "applied")


def next_receipt_no(s: Session, on: date) -> str:
    """BKS-2026-000123: one running number per year. The unique column stops any clash."""
    prefix = f"BKS-{on.year}-"
    last = s.scalar(select(m.Payment.receipt_no).where(m.Payment.receipt_no.like(prefix + "%"))
                    .order_by(m.Payment.receipt_no.desc()).limit(1))
    return f"{prefix}{(int(last.split('-')[2]) + 1 if last else 1):06d}"


def preview_payment(s: Session, member: m.Member, months: int, codes: list[str] | None) -> dict:
    """What paying `months` months of the chosen subscriptions would cover. The caller must roll back afterwards."""
    subs = [x for x in member.subscriptions if codes is None or x.key in codes]
    if not subs:
        raise BillingError("No matching subscription")
    periods, lines, vat, due = [], {}, ZERO, ZERO
    for sub in subs:
        ensure_unpaid_periods(s, sub, months)
        for p in unpaid_periods(sub)[:months]:
            periods.append({"subscription": sub.key, "start": p.start_date, "end": p.end_date, "amount_due": str(balance(p))})
            for l in p.lines:
                lines[l.charge_name] = money(lines.get(l.charge_name, ZERO) + l.amount)
            vat = money(vat + p.vat)
            due = money(due + balance(p))
    untaxed = money(sum(lines.values(), ZERO))
    return {"periods": periods, "lines": [{"name": k, "amount": str(v)} for k, v in lines.items()],
            "untaxed": str(untaxed), "vat": str(vat), "total": str(money(untaxed + vat)), "amount_due": str(due)}
