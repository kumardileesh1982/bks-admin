"""Business rules on top of the database. Every change is written to the audit log."""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import delete, or_, select, text, update
from sqlalchemy.orm import Session, selectinload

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
    return money(sum((l.amount for l in p.lines if not l.waived), ZERO) + p.vat)


def balance(p: m.Period) -> Decimal:
    if p.waived:
        return ZERO
    return money(period_total(p) - sum((a.amount for a in p.allocations), ZERO))


def _new_period(s: Session, sub: m.MemberSubscription, flush: bool = True) -> m.Period:
    start = sub.next_start
    end = add_one_month(start, sub.anchor_day)
    lines = [m.PeriodLine(charge_name=c.name, amount=money(_rate_on(c, start))) for c in sub.type.charges]
    untaxed = money(sum((l.amount for l in lines), ZERO))
    p = m.Period(subscription=sub, start_date=start, end_date=end - timedelta(days=1), vat=money(untaxed * VAT_RATE), lines=lines)
    s.add(p)
    sub.next_start = end
    if flush:
        s.flush()
    return p


def accrue(s: Session, sub: m.MemberSubscription, as_of: date):
    """Create every period that has started by as_of. Safe to call again and again."""
    if sub.ended_on:
        as_of = min(as_of, sub.ended_on)
    if sub.next_start > as_of:
        return
    s.flush()
    s.refresh(sub, ["next_start"], with_for_update=True)  # two people opening one member at once stay in step
    while sub.next_start <= as_of:
        _new_period(s, sub)


def accrue_all(s: Session, as_of: date):
    """The same for every subscription, saved in one go."""
    late = select(m.MemberSubscription).where(m.MemberSubscription.next_start <= as_of, or_(
        m.MemberSubscription.ended_on.is_(None), m.MemberSubscription.next_start <= m.MemberSubscription.ended_on)).options(
        selectinload(m.MemberSubscription.type).selectinload(m.SubscriptionType.charges).selectinload(m.ChargeType.rates)
    ).with_for_update(of=m.MemberSubscription)
    for sub in s.scalars(late).all():
        while sub.next_start <= (min(as_of, sub.ended_on) if sub.ended_on else as_of):
            _new_period(s, sub, flush=False)
    s.flush()


def unpaid_periods(sub: m.MemberSubscription) -> list[m.Period]:
    return sorted((p for p in sub.periods if balance(p) > ZERO), key=lambda p: p.start_date)


def ensure_unpaid_periods(s: Session, sub: m.MemberSubscription, n: int):
    while len(unpaid_periods(sub)) < n:
        if sub.ended_on and sub.next_start > sub.ended_on:
            if unpaid_periods(sub):
                return  # only what is left can be paid
            raise BillingError(f"{sub.label} has ended and nothing is due")
        _new_period(s, sub)


def chosen_periods(s: Session, sub: m.MemberSubscription, months: int, as_of: date) -> list[m.Period]:
    """The oldest unpaid months. 0 months means every month that is outstanding on this day."""
    if months == 0:
        accrue(s, sub, as_of)
        return [p for p in unpaid_periods(sub) if p.start_date <= as_of]
    ensure_unpaid_periods(s, sub, months)
    return unpaid_periods(sub)[:months]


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
                     family: m.FamilyMember | None = None):
    t = s.scalar(select(m.SubscriptionType).where(m.SubscriptionType.code == code))
    if t is None:
        raise BillingError(f"Unknown subscription {code}")
    if member.status in ("pending", "refused"):
        raise BillingError("This membership is not approved yet")
    if family and (code == "membership" or not t.for_family):
        raise BillingError(f"Associate members (spouse and children) cannot take {t.name}")
    if t.requires_membership and not any(x.type.code == "membership" and not x.person for x in member.subscriptions):
        raise BillingError(f"{t.name} needs an active Membership")
    sub = m.MemberSubscription(member=member, type=t, person=family.name if family else "", family_id=family.id if family else None, next_start=next_start, anchor_day=anchor_day or next_start.day)
    s.add(sub)
    s.flush()
    audit(s, who, "subscription", sub.id, "add", after={"member": member.member_number, "type": code, "for": family.name if family else "member", "next_start": str(next_start)})
    return sub


def set_member_status(s: Session, member: m.Member, status: str, reason: str, who: str, from_date: date, until_date: date | None = None):
    if status not in ("active", "on_hold", "left", "pending", "refused"):
        raise BillingError("Unknown status")
    before = member.status
    member.status = status
    s.add(m.MemberStatusEvent(member_id=member.id, status=status, from_date=from_date, until_date=until_date, reason=reason, created_by=who))
    audit(s, who, "member", member.id, "status", before={"status": before}, after={"status": status, "reason": reason})


def apply_expired_holds(s: Session, today: date) -> int:
    """Put members back to active when their hold has an end date that has passed.
    Only the latest status counts: an older, finished hold must not end a new one."""
    n = 0
    for member in s.scalars(select(m.Member).where(m.Member.status == "on_hold")).all():
        ev = s.scalar(select(m.MemberStatusEvent).where(m.MemberStatusEvent.member_id == member.id)
                      .order_by(m.MemberStatusEvent.id.desc()).limit(1))
        if ev and ev.status == "on_hold" and ev.until_date and ev.until_date <= today:
            set_member_status(s, member, "active", "Hold ended", "system", today)
            n += 1
    return n


def can_use_services(member: m.Member) -> bool:
    """On hold or left: no login and no service of any kind."""
    return member.status == "active"


# ---- payments ------------------------------------------------------------
def receive_payment(s: Session, member: m.Member, amount, method: str, paid_on: date, receipt_no: str, who: str,
                    months: int = 1, codes: list[str] | None = None, force: bool = False, split: list | None = None, account_id: int | None = None, as_of: date | None = None) -> m.Payment:
    amount = money(amount)
    subs = [x for x in member.subscriptions if codes is None or x.key in codes]
    if not subs:
        raise BillingError("No matching subscription")
    dup = s.scalar(select(m.Payment).where(m.Payment.member_id == member.id, m.Payment.kind == "subscription", m.Payment.amount == amount,
                                           m.Payment.paid_on == paid_on, m.Payment.method == method,
                                           m.Payment.reverses_id.is_(None),
                                           m.Payment.id.not_in(select(m.Payment.reverses_id).where(m.Payment.reverses_id.is_not(None)))).limit(1))
    if dup and not force:
        raise DuplicatePayment("Same member, amount, method and day already saved")
    targets: list[m.Period] = []
    for sub in subs:
        targets += chosen_periods(s, sub, months, as_of or paid_on)
    targets.sort(key=lambda p: (p.start_date, p.id))
    if not targets:
        raise BillingError("Nothing is outstanding. Choose the number of months.")
    if amount > money(sum((balance(p) for p in targets), ZERO)):
        raise BillingError("The amount is more than the selected months")
    pay = m.Payment(member_id=member.id, amount=amount, method=method, paid_on=paid_on, receipt_no=receipt_no, created_by=who, split=split, account_id=account_id)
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


def reverse_payment(s: Session, payment: m.Payment, reason: str, who: str, on: date | None = None) -> m.Payment:
    """`on` is the day the reversal is made, so a day that is already closed keeps its total."""
    if payment.reverses_id or s.scalar(select(m.Payment).where(m.Payment.reverses_id == payment.id)):
        raise BillingError("This payment is already reversed, or is itself a reversal")
    rev = m.Payment(member_id=payment.member_id, amount=-payment.amount, method=payment.method, paid_on=on or payment.paid_on,
                    receipt_no=payment.receipt_no + "-R", reverses_id=payment.id, reason=reason, created_by=who, kind=payment.kind,
                    payer_name=payment.payer_name, party_id=payment.party_id, about=payment.about, reference=payment.reference, desk_id=payment.desk_id,
                    vat=-payment.vat if payment.vat is not None else None, account_id=payment.account_id, ledger_id=payment.ledger_id, details=payment.details,
                    split=[{**x, "amount": f"{-Decimal(x['amount']):.3f}"} for x in payment.split] if payment.split else None)
    s.add(rev)
    s.flush()
    for a in list(payment.allocations):
        period = s.get(m.Period, a.period_id)  # keep a reference while adding to it
        period.allocations.append(m.Allocation(payment_id=rev.id, amount=-a.amount))
    for a in s.scalars(select(m.BillAllocation).where(m.BillAllocation.payment_id == payment.id)).all():
        s.add(m.BillAllocation(payment_id=rev.id, bill_id=a.bill_id, amount=-a.amount))
    s.flush()
    audit(s, who, "payment", payment.id, "reverse", after={"reversal": rev.id, "reason": reason})
    return rev


def correct_paid_up_to(s: Session, sub: m.MemberSubscription, day: date):
    """The admin corrects "paid up to". Months the system worked out are made again from the next day. Months with money stay untouched."""
    start = day + timedelta(days=1)
    s.flush()
    s.expire(sub, ["periods"])
    if any(p.start_date >= start and sum((a.amount for a in p.allocations), ZERO) > ZERO for p in sub.periods):
        raise BillingError("A payment is saved for months after this date. Return that receipt first.")
    kept = any(p.start_date == start for p in sub.periods)  # a month already starts on that day: it and the ones after it are right
    for p in list(sub.periods):
        if kept and p.start_date >= start:
            p.waived = p.waived and p.start_date != start  # the admin says this month is the next one due
        elif p.allocations or p.waived or any(x.waived for x in p.lines):
            p.waived = p.waived or balance(p) > ZERO  # it has receipts or a waive off, so it stays in the history but is not due
        else:
            s.execute(delete(m.PeriodLine).where(m.PeriodLine.period_id == p.id))
            s.execute(delete(m.Period).where(m.Period.id == p.id))
    s.flush()
    s.expire(sub, ["periods"])
    if not kept:
        sub.next_start, sub.anchor_day = start, start.day


def set_paid_till(s: Session, days: dict[int, date], who: str):
    """Many members at once: the membership is paid up to this day. Only for members without payments or waive offs here."""
    t = s.scalar(select(m.SubscriptionType).where(m.SubscriptionType.code == "membership"))
    s.flush()
    have = dict(s.execute(select(m.MemberSubscription.member_id, m.MemberSubscription.id).where(m.MemberSubscription.type_id == t.id, m.MemberSubscription.person == "")).all())
    old = [{"id": have[i], "next_start": d + timedelta(days=1), "anchor_day": (d + timedelta(days=1)).day} for i, d in days.items() if i in have]
    for part in (old[i:i + 500] for i in range(0, len(old), 500)):
        periods = select(m.Period.id).where(m.Period.subscription_id.in_([x["id"] for x in part]))
        s.execute(delete(m.PeriodLine).where(m.PeriodLine.period_id.in_(periods)).execution_options(synchronize_session=False))
        s.execute(delete(m.Period).where(m.Period.subscription_id.in_([x["id"] for x in part])).execution_options(synchronize_session=False))
        s.execute(update(m.MemberSubscription), part)
    new = [m.MemberSubscription(member_id=i, type_id=t.id, person="", next_start=d + timedelta(days=1), anchor_day=(d + timedelta(days=1)).day) for i, d in days.items() if i not in have]
    s.add_all(new)
    s.flush()
    for x in new:
        audit(s, who, "subscription", x.id, "add", after={"type": "membership", "for": "member", "next_start": str(x.next_start), "import": True})
    s.flush()
    s.expire_all()  # what was read before is no longer right


# ---- waive offs ----------------------------------------------------------
def _before_restart(sub: m.MemberSubscription, day: date) -> list[m.Period]:
    return [p for p in unpaid_periods(sub) if p.start_date < day]


def request_waiver(s: Session, member: m.Member, period_ids: list[int], reason: str, committee_ref: str, who: str,
                   large_months: int = 6, restart: tuple[m.MemberSubscription, date] | None = None, charges: list[str] | None = None) -> m.Waiver:
    if restart:
        sub, day = restart
        if sub.member_id != member.id:
            raise BillingError("The subscription must belong to this member")
        _check_restart(sub, day)
        period_ids = [p.id for p in _before_restart(sub, day)]
    else:
        open_ids = {p.id for sub in member.subscriptions for p in unpaid_periods(sub)}
        if not period_ids or not set(period_ids) <= open_ids:
            raise BillingError("Choose unpaid months of this member")
        if charges is not None:
            _check_charges(s, period_ids, charges)
    if s.scalar(select(m.Waiver.id).where(m.Waiver.member_id == member.id, m.Waiver.status == "pending").limit(1)):
        raise BillingError("This member already has a waive off waiting for approval")
    w = m.Waiver(member_id=member.id, reason=reason, committee_ref=committee_ref, requested_by=who, status="pending",
                 large=len(period_ids) > large_months, period_ids=list(period_ids), kind="restart" if restart else "months" if charges is None else "charges", charges=charges,
                 subscription_id=restart[0].id if restart else None, restart_date=restart[1] if restart else None)
    s.add(w)
    s.flush()
    audit(s, who, "waiver", w.id, "request", after={"member": member.member_number, "kind": w.kind, "periods": len(period_ids), "large": w.large})
    return w


def _check_charges(s: Session, period_ids: list[int], charges: list[str]):
    """Only some charges: something must stay, and nothing already paid may be waived."""
    for pid in period_ids:
        p = s.get(m.Period, pid)
        chosen, rest = [x for x in p.lines if not x.waived and x.charge_name in charges], [x for x in p.lines if not x.waived and x.charge_name not in charges]
        when = f"{p.start_date:%d/%m/%Y}"
        if not chosen:
            raise BillingError(f"The month from {when} does not have the chosen charge")
        if not rest:
            raise BillingError("All charges are chosen. Use Waive months.")
        left = money(sum((x.amount for x in rest), ZERO))
        if sum((a.amount for a in p.allocations), ZERO) > left + money(left * VAT_RATE):
            raise BillingError(f"Too much is already paid for the month from {when}")


def _apply_charges(s: Session, w: m.Waiver):
    open_ids = [pid for pid in w.period_ids if balance(s.get(m.Period, pid)) > ZERO]  # a month paid in the meantime stays paid
    _check_charges(s, open_ids, w.charges)
    for pid in open_ids:
        p = s.get(m.Period, pid)
        for x in p.lines:
            x.waived = x.waived or x.charge_name in w.charges
        p.vat = money(sum((x.amount for x in p.lines if not x.waived), ZERO) * VAT_RATE)


def _check_restart(sub: m.MemberSubscription, day: date):
    if any(p.allocations and (p.start_date >= day or (p.end_date >= day and balance(p) < period_total(p))) for p in sub.periods):
        raise BillingError("Payments are recorded for months on or after that date. Choose a later date.")


def _apply_restart(s: Session, w: m.Waiver):
    """Waive every unpaid month before the date, then start a fresh month on the date."""
    sub = s.get(m.MemberSubscription, w.subscription_id)
    _check_restart(sub, w.restart_date)
    for p in _before_restart(sub, w.restart_date):
        p.waived = True
    for p in [p for p in sub.periods if p.start_date >= w.restart_date]:
        s.delete(p)  # unpaid months the system worked out itself; they are made again from the new date
    s.flush()
    s.expire(sub, ["periods"])
    sub.next_start, sub.anchor_day = w.restart_date, w.restart_date.day


def approve_waiver(s: Session, w: m.Waiver, approver: str, role: str):
    """`role`: "first", or "large" for a person who can also give the second approval of a large waive off."""
    role = {"treasurer": "first", "general_secretary": "first", "president": "large"}.get(role, role)  # requests from before
    if role not in ("first", "large"):
        raise BillingError("You cannot approve waive offs")
    if w.status != "pending":
        raise BillingError(f"This request is already {w.status}")
    if approver == w.requested_by:
        raise BillingError("The person who prepared a request cannot approve it")
    if w.approvers and approver not in w.approvers:
        raise BillingError("This request was sent to another person for approval")
    if any(a.approver == approver for a in w.approvals):
        raise BillingError("Already approved by this person")
    w.approvals.append(m.WaiverApproval(approver=approver, role=role))
    s.flush()
    done, large = {a.approver for a in w.approvals}, any(a.role in ("large", "president") for a in w.approvals)
    ok = set(w.approvers) <= done if w.approvers else len(done) >= 2 and large if w.large else True
    audit(s, approver, "waiver", w.id, "approve", after={"role": role})
    if ok:
        if w.kind == "restart":
            _apply_restart(s, w)
        elif w.kind == "charges":
            _apply_charges(s, w)
        else:
            for pid in w.period_ids:
                p = s.get(m.Period, pid)
                if balance(p) > ZERO:  # a month paid while the request was waiting stays paid
                    p.waived = True
        w.status = "approved"
        audit(s, approver, "waiver", w.id, "applied")


def reject_waiver(s: Session, w: m.Waiver, who: str, role: str, note: str):
    if w.status != "pending":
        raise BillingError(f"This request is already {w.status}")
    if w.approvers and who not in w.approvers:
        raise BillingError("This request was sent to another person for approval")
    w.status, w.decided_note = "rejected", note
    audit(s, who, "waiver", w.id, "reject", after={"note": note})


def next_number(s: Session, column, prefix: str, on: date) -> str:
    """One running number per year, such as BKS-2026-000123. On PostgreSQL two desks wait for each other here."""
    start = f"{prefix}-{on.year}-"
    if s.get_bind().dialect.name == "postgresql":
        s.execute(text("select pg_advisory_xact_lock(hashtext(:k))"), {"k": start})
    last = s.scalar(select(column).where(column.like(start + "%")).order_by(column.desc()).limit(1))
    return f"{start}{(int(last.split('-')[2]) + 1 if last else 1):06d}"


def next_receipt_no(s: Session, on: date) -> str:
    return next_number(s, m.Payment.receipt_no, "BKS", on)


def preview_payment(s: Session, member: m.Member, months: int, codes: list[str] | None, as_of: date) -> dict:
    """What paying `months` months (0: all that is outstanding) of the chosen subscriptions would cover. The caller must roll back afterwards."""
    subs = [x for x in member.subscriptions if codes is None or x.key in codes]
    if not subs:
        raise BillingError("No matching subscription")
    periods, lines, vat, due = [], {}, ZERO, ZERO
    for sub in subs:
        for p in chosen_periods(s, sub, months, as_of):
            periods.append({"subscription": sub.key, "start": p.start_date, "end": p.end_date, "amount_due": str(balance(p))})
            for l in (x for x in p.lines if not x.waived):
                lines[l.charge_name] = money(lines.get(l.charge_name, ZERO) + l.amount)
            vat = money(vat + p.vat)
            due = money(due + balance(p))
    untaxed = money(sum(lines.values(), ZERO))
    return {"periods": periods, "lines": [{"name": k, "amount": str(v)} for k, v in lines.items()],
            "untaxed": str(untaxed), "vat": str(vat), "total": str(money(untaxed + vat)), "amount_due": str(due)}
