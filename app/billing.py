"""Billing rules for BKS subscriptions.

Rules (agreed in the proposal):
- A subscription is paid in monthly periods. Each period has a start date and an
  end date. The end date is the last day covered; the next period starts the day after.
  A period is due from its start date.
- The first period starts from the subscription's Paid Up To date, or from the
  Date Joined if there is none.
- Month ends are clamped (31 Jan -> 28 Feb) but the original day comes back later
  (28 Feb -> 31 Mar), so dates do not drift.
- Rates are stored before VAT. Odoo invoices print unit prices that already include
  VAT, so the system always works from the rate before VAT.
- Outstanding dues are calculated from periods, payments and waivers. Never stored.
"""
from __future__ import annotations

import calendar
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

ZERO = Decimal("0.000")
VAT_RATE = Decimal("0.10")

# Monthly rates before VAT (BD), from the sample invoices.
SUBSCRIPTION_CHARGES: dict[str, list[tuple[str, Decimal]]] = {
    "membership": [
        ("Membership Subscription", Decimal("1.500")),
        ("Building Maintenance", Decimal("0.500")),
        ("Welfare Fund", Decimal("0.500")),
    ],
    "badminton": [("Badminton", Decimal("3.000"))],
}


def money(value) -> Decimal:
    return Decimal(value).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)


def add_one_month(d: date, anchor_day: int) -> date:
    """Move one month on, using anchor_day (clamped to the month length)."""
    year = d.year + d.month // 12
    month = d.month % 12 + 1
    return date(year, month, min(anchor_day, calendar.monthrange(year, month)[1]))


@dataclass
class Period:
    start: date
    end: date  # last day covered
    lines: list[tuple[str, Decimal]]
    vat: Decimal = ZERO

    @property
    def untaxed(self) -> Decimal:
        return money(sum((a for _, a in self.lines), ZERO))

    @property
    def total(self) -> Decimal:
        return money(self.untaxed + self.vat)

    @property
    def due_date(self) -> date:
        return self.start


def build_periods(
    start: date,
    months: int,
    charges: list[tuple[str, Decimal]],
    anchor_day: int | None = None,
    vat_rate: Decimal = VAT_RATE,
) -> list[Period]:
    anchor = anchor_day or start.day
    periods: list[Period] = []
    cursor = start
    for _ in range(months):
        nxt = add_one_month(cursor, anchor)
        lines = [(name, money(rate)) for name, rate in charges]
        untaxed = money(sum((a for _, a in lines), ZERO))
        periods.append(Period(cursor, nxt - timedelta(days=1), lines, money(untaxed * vat_rate)))
        cursor = nxt
    return periods


def invoice_totals(periods: list[Period]) -> dict[str, Decimal]:
    untaxed = money(sum((p.untaxed for p in periods), ZERO))
    vat = money(sum((p.vat for p in periods), ZERO))
    return {"untaxed": untaxed, "vat": vat, "total": money(untaxed + vat)}


@dataclass
class PeriodState:
    period: Period
    paid: Decimal = ZERO
    waived: bool = False

    @property
    def balance(self) -> Decimal:
        return ZERO if self.waived else money(self.period.total - self.paid)


def allocate_payment(states: list[PeriodState], amount: Decimal) -> Decimal:
    """Apply a payment to the oldest unpaid periods first. Returns any left over."""
    left = money(amount)
    for s in sorted(states, key=lambda s: s.period.start):
        if left <= ZERO:
            break
        if s.waived or s.balance <= ZERO:
            continue
        take = min(left, s.balance)
        s.paid = money(s.paid + take)
        left = money(left - take)
    return left


def outstanding(states: list[PeriodState], as_of: date) -> Decimal:
    """Amount due on `as_of`: periods that have started and are not paid or waived."""
    return money(sum((s.balance for s in states if s.period.due_date <= as_of), ZERO))
