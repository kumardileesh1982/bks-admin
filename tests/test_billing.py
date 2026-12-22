from datetime import date
from decimal import Decimal as D

from app.billing import (SUBSCRIPTION_CHARGES, PeriodState, add_one_month, allocate_payment,
                         build_periods, invoice_totals, outstanding)

M = SUBSCRIPTION_CHARGES["membership"]
B = SUBSCRIPTION_CHARGES["badminton"]


def test_month_end_clamps_then_returns_to_original_day():
    d, seen = date(2026, 1, 31), []
    for _ in range(4):
        d = add_one_month(d, 31)
        seen.append(d)
    assert seen == [date(2026, 2, 28), date(2026, 3, 31), date(2026, 4, 30), date(2026, 5, 31)]


def test_year_end_rollover():
    assert add_one_month(date(2026, 12, 30), 30) == date(2027, 1, 30)


def test_odoo_invoice_42927_membership_and_badminton_6_months():
    periods = build_periods(date(2026, 6, 30), 6, B + M)
    assert periods[0].start == date(2026, 6, 30)
    assert periods[-1].end == date(2026, 12, 29)  # Odoo "Date End"
    t = invoice_totals(periods)
    assert (t["untaxed"], t["vat"], t["total"]) == (D("33.000"), D("3.300"), D("36.300"))
    per_charge = {n: sum(a for p in periods for m, a in p.lines if m == n) for n, _ in B + M}
    assert per_charge == {"Badminton": D("18.000"), "Membership Subscription": D("9.000"),
                          "Building Maintenance": D("3.000"), "Welfare Fund": D("3.000")}


def test_odoo_invoice_41896_membership_12_months():
    t = invoice_totals(build_periods(date(2025, 12, 30), 12, M))
    assert (t["untaxed"], t["vat"], t["total"]) == (D("30.000"), D("3.000"), D("33.000"))


def _states():
    return [PeriodState(p) for p in build_periods(date(2026, 10, 1), 3, M + B)]


def test_outstanding_follows_period_end_dates():
    s = _states()
    assert outstanding(s, date(2026, 11, 20)) == D("12.100")  # third period starts 1 Dec
    assert outstanding(s, date(2026, 12, 1)) == D("18.150")
    assert outstanding(s, date(2026, 9, 30)) == D("0.000")


def test_payment_goes_to_oldest_period_first():
    s = _states()
    assert allocate_payment(s, D("12.100")) == D("0.000")
    assert outstanding(s, date(2026, 11, 20)) == D("0.000")
    assert s[2].balance == D("6.050")  # third period still unpaid, but not due yet


def test_part_payment():
    s = _states()
    allocate_payment(s, D("10.000"))
    assert s[0].balance == D("0.000") and s[1].balance == D("2.100")
    assert outstanding(s, date(2026, 11, 20)) == D("2.100")


def test_waived_period_is_not_due():
    s = _states()
    s[0].waived = True
    assert outstanding(s, date(2026, 11, 20)) == D("6.050")


def test_overpayment_returns_remainder():
    s = _states()
    assert allocate_payment(s, D("30.000")) == D("0.000") + D("30.000") - D("18.150")


def test_due_from_the_day_after_paid_till():
    # paid till 30/11/2026: December is 1 to 31 and is due on 1 December
    s = [PeriodState(p) for p in build_periods(date(2026, 12, 1), 2, M)]
    assert (s[0].period.start, s[0].period.end) == (date(2026, 12, 1), date(2026, 12, 31))
    assert outstanding(s, date(2026, 11, 30)) == D("0.000")
    assert outstanding(s, date(2026, 12, 1)) == D("2.750")
    assert outstanding(s, date(2027, 1, 1)) == D("5.500")
