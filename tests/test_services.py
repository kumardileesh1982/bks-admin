from datetime import date
from decimal import Decimal as D

import pytest

from app import models as m
from app.importer import import_members, normalize_phone
from app.access_rules import everyone
from app.services import (BillingError, DuplicatePayment, add_subscription, apply_expired_holds, approve_waiver,
                          can_use_services, outstanding, paid_up_to, receive_payment,
                          request_waiver, reverse_payment, set_member_status)

AS_OF = date(2026, 11, 20)


def member(s, number="10001", upto=date(2026, 10, 1), badminton=True):
    mem = m.Member(member_number=number, name="Sample Member")
    s.add(mem)
    s.flush()
    add_subscription(s, mem, "membership", upto, "test")
    if badminton:
        add_subscription(s, mem, "badminton", upto, "test")
    return mem


def test_outstanding_matches_the_design_example(s):
    mem = member(s)
    assert outstanding(s, mem, AS_OF)["total"] == D("12.100")
    assert outstanding(s, mem, date(2026, 12, 1))["total"] == D("18.150")


def test_badminton_needs_membership(s):
    mem = m.Member(member_number="2", name="X")
    s.add(mem)
    s.flush()
    with pytest.raises(BillingError):
        add_subscription(s, mem, "badminton", date(2026, 1, 1), "t")


def test_payment_moves_paid_up_to_and_clears_dues(s):
    mem = member(s)
    outstanding(s, mem, AS_OF)
    receive_payment(s, mem, "12.100", "cash", AS_OF, "R1", "staff", months=2)
    assert outstanding(s, mem, AS_OF)["total"] == D("0.000")
    assert {paid_up_to(x) for x in mem.subscriptions} == {date(2026, 11, 30)} or all(
        paid_up_to(x) >= date(2026, 11, 30) for x in mem.subscriptions)


def test_advance_payment_creates_future_periods(s):
    mem = member(s, upto=date(2026, 11, 20), badminton=False)
    receive_payment(s, mem, "33.000", "card", AS_OF, "R2", "staff", months=12)
    assert paid_up_to(mem.subscriptions[0]) == date(2027, 11, 19)
    assert outstanding(s, mem, date(2027, 6, 1))["total"] == D("0.000")


def test_duplicate_payment_is_stopped(s):
    mem = member(s)
    receive_payment(s, mem, "12.100", "cash", AS_OF, "R1", "staff", months=2)
    with pytest.raises(DuplicatePayment):
        receive_payment(s, mem, "12.100", "cash", AS_OF, "R2", "staff", months=2)


def test_overpayment_is_refused(s):
    mem = member(s)
    with pytest.raises(BillingError):
        receive_payment(s, mem, "50.000", "cash", AS_OF, "R1", "staff", months=2)


def test_reversal_restores_dues_and_cannot_repeat(s):
    mem = member(s)
    pay = receive_payment(s, mem, "12.100", "cash", AS_OF, "R1", "staff", months=2)
    reverse_payment(s, pay, "wrong member", "staff")
    assert outstanding(s, mem, AS_OF)["total"] == D("12.100")
    with pytest.raises(BillingError):
        reverse_payment(s, pay, "again", "staff")


def test_large_waiver_needs_president_and_not_the_requester(s):
    mem = member(s, upto=date(2026, 1, 31), badminton=False)
    outstanding(s, mem, date(2026, 11, 30))
    ids = [p.id for p in mem.subscriptions[0].periods][:8]
    w = request_waiver(s, mem, ids, "returned from abroad", "Meeting 14 Nov, item 6", "clerk")
    assert w.large
    with pytest.raises(BillingError):
        approve_waiver(s, w, "clerk", "treasurer")
    approve_waiver(s, w, "t1", "treasurer")
    assert w.status == "pending"
    approve_waiver(s, w, "p1", "president")
    assert w.status == "approved"
    assert outstanding(s, mem, date(2026, 11, 30))["total"] == D("8.250")  # 3 periods left


def verdict(s, mem, today=AS_OF):
    s.flush()
    return next(p for p in everyone(s, today, mem.id) if p["relation"] == "member")["verdict"]


def test_hold_blocks_services_and_access(s):
    mem = member(s, upto=date(2027, 3, 31))
    assert can_use_services(mem) and verdict(s, mem).allowed
    set_member_status(s, mem, "on_hold", "working abroad", "staff", AS_OF, date(2027, 1, 5))
    assert not can_use_services(mem) and not verdict(s, mem).allowed
    assert apply_expired_holds(s, date(2027, 1, 6)) == 1
    assert can_use_services(mem)
    # a new hold without an end date is not ended by the old one
    set_member_status(s, mem, "on_hold", "again", "staff", date(2027, 2, 1))
    s.flush()
    assert apply_expired_holds(s, date(2027, 2, 2)) == 0


def test_expired_membership_blocked_until_manual_allow(s):
    mem = member(s, upto=date(2026, 10, 1))
    v = verdict(s, mem)
    assert not v.allowed and v.reason == "Dues pending"
    s.add(m.AccessOverride(member_id=mem.id, allow=True, until=date(2027, 1, 31), reason="committee"))
    v = verdict(s, mem)
    assert v.allowed and v.until == date(2027, 1, 31)
    set_member_status(s, mem, "left", "moved away", "staff", AS_OF)
    assert not verdict(s, mem).allowed  # a manual allow never brings back a member who left


def test_audit_log_records_changes(s):
    mem = member(s)
    receive_payment(s, mem, "12.100", "cash", AS_OF, "R1", "staff", months=2)
    actions = {a.action for a in s.query(m.AuditLog)}
    assert {"add", "receive"} <= actions


def test_phone_cleaning():
    assert normalize_phone("3912 3456, 9188 7766 5544")[0][0] == "+97339123456"
    assert normalize_phone("+91 94470 12345")[0] == ["+919447012345"]
    assert normalize_phone("12345")[1] is True


def test_import_creates_members_and_flags_gaps(s):
    rows = [{"Member Number": 10002.0, "Old Member Number": "A1", "Name": "Sample One", "Mobile": "3912 3456",
             "Date Joined": "2015-03-12", "Last Membership Date": "2026-12-31"},
            {"Member Number": "10003", "Name": "Sample Two", "Mobile": None, "Date Joined": None,
             "Last Membership Date": "2026-06-30"}]
    rep = import_members(s, rows)
    assert rep["created"] == 2 and len(rep["review"]) == 1
    one = s.query(m.Member).filter_by(member_number="10002").one()
    assert one.mobile == "+97339123456" and paid_up_to(one.subscriptions[0]) == date(2026, 12, 31) and one.subscriptions[0].next_start == date(2027, 1, 1)
    assert import_members(s, rows)["skipped_existing"] == 2
