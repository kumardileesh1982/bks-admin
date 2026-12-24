from datetime import date, timedelta
from io import BytesIO

import pytest
from openpyxl import Workbook, load_workbook

from app import models as m
from app.access_rules import birthday
from app.api_members import today
from app.reports import dues, paid_dates
from app.services import add_subscription, balance, outstanding, paid_up_to, receive_payment, reverse_payment
from helpers import headers, user
from sqlalchemy import select


@pytest.fixture
def office(env):
    client, Session = env
    for name, role in (("boss", "admin"), ("clerk", "office_staff"), ("sec", "office_secretary"), ("tre", "treasurer"), ("pres", "president"),
                       ("guard", "security"), ("shuttle", "badminton"), ("lib", "library")):
        user(Session, name, role)
    return client, Session, lambda n: headers(client, n)


def person(Session, number, months_ago, name="Sample", badminton=False, **more):
    with Session() as s:
        x = m.Member(member_number=number, name=name, mobile="+97339000000", **more)
        s.add(x)
        s.flush()
        start = today() - timedelta(days=30 * months_ago + 5)
        add_subscription(s, x, "membership", start, "test")
        if badminton:
            add_subscription(s, x, "badminton", start, "test")
        s.commit()


def test_bulk_dues_match_the_single_member_calculation(s):
    day = date(2026, 12, 20)
    for i, start in enumerate([date(2026, 1, 31), date(2026, 9, 10), date(2026, 12, 21), date(2026, 12, 20)]):
        x = m.Member(member_number=str(i), name=f"P{i}")
        s.add(x)
        s.flush()
        add_subscription(s, x, "membership", start, "t")
        add_subscription(s, x, "badminton", start, "t")
        outstanding(s, x, day)
    first = s.scalar(select(m.Member).where(m.Member.name == "P0"))
    pay = receive_payment(s, first, "8.250", "cash", day, "R1", "t", months=3, codes=["membership"])
    receive_payment(s, first, "2.750", "cash", day, "R2", "t", months=1, codes=["membership"])
    reverse_payment(s, pay, "wrong", "t", day)
    s.commit()
    rows = dues(s, day, day)
    paid = paid_dates(s)
    for x in s.scalars(select(m.Member)):
        single = outstanding(s, x, day)
        assert sum(r["due"] for r in rows if r["member_number"] == x.member_number) == single["total"]
        assert paid[x.id] == paid_up_to(x.subscriptions[0])
    before = s.query(m.Period).count()
    assert sum(r["months"] for r in dues(s, date(2027, 3, 1), day)) > sum(r["months"] for r in rows)
    assert s.query(m.Period).count() == before  # looking ahead saves nothing


def test_dues_list_excel_and_who_sees_it(office):
    client, Session, h = office
    person(Session, "1", 4, badminton=True)
    person(Session, "2", 2, status="left")
    r = client.get("/reports/dues", headers=h("clerk")).json()
    assert r["people"] == 1 and {x["code"] for x in r["rows"]} == {"membership", "badminton"}
    assert client.get("/reports/dues?inactive=true", headers=h("clerk")).json()["people"] == 2
    only = client.get("/reports/dues?code=membership", headers=h("shuttle")).json()  # asks for membership, gets badminton only
    assert {x["code"] for x in only["rows"]} == {"badminton"}
    assert client.get("/reports/dues", headers=h("lib")).status_code == 403
    ws = load_workbook(BytesIO(client.get("/reports/dues.xlsx", headers=h("clerk")).content)).active
    assert ws.max_row == 3 and ws.cell(2, 9).value == r["rows"][0]["months"]


def test_dashboard_follows_role_and_switches(office):
    client, Session, h = office
    person(Session, "1", 4, badminton=True)
    codes = lambda who: [c["code"] for c in client.get("/dashboard", headers=h(who)).json()]
    assert set(codes("boss")) == {"dues", "badminton", "members", "waivers", "invoices", "problems", "desks", "events", "access", "library", "activity"}
    assert codes("shuttle") == ["badminton"] and codes("guard") == [] and codes("lib") == ["library", "activity"]
    client.put("/settings/dashboard", json={"role": "library", "off": ["activity"]}, headers=h("boss"))
    assert codes("lib") == ["library"]
    assert client.put("/settings/dashboard", json={"role": "library", "off": []}, headers=h("tre")).status_code == 403


def test_waive_months_and_refuse(office):
    client, Session, h = office
    person(Session, "1", 3)
    w = client.get("/members/1/waivable", headers=h("clerk")).json()["subscriptions"][0]
    ids = [p["id"] for p in w["periods"]][:2]
    body = {"kind": "months", "period_ids": ids, "reason": "Abroad", "committee_ref": "Meeting 5"}
    first = client.post("/members/1/waivers", json=body, headers=h("clerk")).json()["id"]
    assert client.post("/members/1/waivers", json=body, headers=h("clerk")).status_code == 409  # one at a time
    assert client.post(f"/waivers/{first}/approve", json={}, headers=h("clerk")).status_code == 403
    assert client.post(f"/waivers/{first}/reject", json={"note": ""}, headers=h("tre")).status_code == 409
    assert client.post(f"/waivers/{first}/reject", json={"note": "No minutes"}, headers=h("tre")).json()["status"] == "rejected"
    before = client.get("/members/1", headers=h("clerk")).json()["total_due"]
    second = client.post("/members/1/waivers", json=body, headers=h("clerk")).json()["id"]
    assert client.get("/members/1", headers=h("clerk")).json()["total_due"] == before
    assert client.post(f"/waivers/{second}/approve", json={}, headers=h("tre")).json()["status"] == "approved"
    assert float(client.get("/members/1", headers=h("clerk")).json()["total_due"]) == float(before) - 5.5


def test_restart_from_a_date(office):
    client, Session, h = office
    person(Session, "1", 10)
    sub = client.get("/members/1/waivable", headers=h("clerk")).json()["subscriptions"][0]["id"]
    start = today() - timedelta(days=3)
    body = {"kind": "restart", "subscription_id": sub, "restart_date": str(start), "reason": "Back from India", "committee_ref": "Meeting 6"}
    r = client.post("/members/1/waivers", json=body, headers=h("clerk")).json()
    assert r["large"]
    assert client.post(f"/waivers/{r['id']}/approve", json={}, headers=h("tre")).json()["status"] == "pending"
    assert client.post(f"/waivers/{r['id']}/approve", json={}, headers=h("pres")).json()["status"] == "approved"
    p = client.get("/members/1", headers=h("clerk")).json()
    assert p["total_due"] == "2.750" and p["subscriptions"][0]["unpaid_periods"][0]["start"] == str(start)
    paid = client.post("/members/1/payments", json={"months": 1, "codes": ["membership"], "method": "cash"}, headers=h("clerk"))
    assert paid.status_code == 201
    body["restart_date"] = str(start - timedelta(days=1))
    assert client.post("/members/1/waivers", json=body, headers=h("clerk")).status_code == 409  # paid months are never undone


def test_reversal_is_dated_the_day_it_is_made_and_can_be_paid_again(office):
    client, Session, h = office
    person(Session, "1", 1)
    body = {"months": 1, "codes": ["membership"], "method": "cash"}
    no = client.post("/members/1/payments", json=body, headers=h("tre")).json()["receipt_no"]
    with Session() as s:
        s.scalar(select(m.Payment)).paid_on = today() - timedelta(days=1)
        s.commit()
    client.post(f"/receipts/{no}/reverse", json={"reason": "wrong member"}, headers=h("tre"))
    rows = client.get("/receipts?kind=subscription", headers=h("tre")).json()
    assert [(r["day"], r["amount"], r["returned"]) for r in rows] == [(str(today()), "-2.750", False), (str(today() - timedelta(days=1)), "2.750", True)]
    assert client.post("/members/1/payments", json=body, headers=h("tre")).status_code == 201


def test_staff_password_reset_and_own_role(office):
    client, Session, h = office
    users = {u["username"]: u["id"] for u in client.get("/users", headers=h("boss")).json()}
    assert client.patch(f"/users/{users['boss']}", json={"role": "library"}, headers=h("boss")).status_code == 422
    assert client.post(f"/users/{users['lib']}/reset-password", json={"temp_password": "new-temp-pass"}, headers=h("boss")).status_code == 200
    r = client.post("/auth/login", json={"username": "lib", "password": "new-temp-pass"}).json()
    assert r["must_change_password"]
    assert client.post(f"/users/{users['lib']}/reset-password", json={"temp_password": "new-temp-pass"}, headers=h("tre")).status_code == 403


def test_settings_are_checked(office):
    client, Session, h = office
    b = h("boss")
    assert client.put("/settings/general", json={"library_days": "0"}, headers=b).status_code == 422
    assert client.put("/settings/general", json={"library_days": "abc"}, headers=b).status_code == 422
    assert client.put("/settings/general", json={"library_days": "10", "vehicle_limit": "1"}, headers=b).json()["changed"] == ["library_days", "vehicle_limit"]
    person(Session, "1", 0)
    assert client.put("/members/1/details", json={"vehicles": "123, 456"}, headers=b).status_code == 422
    assert client.put("/members/1/details", json={"vehicles": "123"}, headers=b).status_code == 200


def test_gate_check_roles_family_and_plates(office):
    client, Session, h = office
    person(Session, "1", -2, name="Paid", extra={"vehicles": "12 34-5"})
    boss = h("boss")
    client.post("/members/1/family", json={"relation": "child", "in_bahrain": False, "school": "Not at school yet", "name": "Kid", "date_of_birth": str(today() - timedelta(days=3000))}, headers=boss)
    client.post("/access/cards/prepare", headers=boss)
    with Session() as s:
        kid, card = s.scalar(select(m.FamilyMember)), s.scalar(select(m.MemberCard))
        kid_id, kid_code, code = kid.id, kid.code, card.code
    guard = h("guard")
    scan = lambda c, **k: client.post("/access/check", json={"code": c, **k}, headers=guard).json()
    assert scan(code)["allowed"] and scan(kid_code)["allowed"] and scan("12345")["allowed"]
    assert not scan("99999")["allowed"]
    assert client.get("/access", headers=guard).status_code == 403 and client.get("/members/1", headers=guard).status_code == 403
    # block only the child
    stop = {"member_number": "1", "family_id": kid_id, "allow": False, "until": str(today()), "reason": "lost card"}
    assert client.post("/access/override", json=stop, headers=h("clerk")).status_code == 403
    assert client.post("/access/override", json=stop, headers=h("sec")).status_code == 200
    assert scan(code)["allowed"] and not scan(kid_code)["allowed"]
    client.post("/access/override/clear", json={"member_number": "1", "family_id": kid_id}, headers=h("sec"))
    assert scan(kid_code)["allowed"]
    # on hold stops the whole family, and a manual allow is refused
    client.post("/members/1/status", json={"status": "on_hold", "reason": "abroad"}, headers=boss)
    assert not any(scan(c)["allowed"] for c in (code, kid_code, "12345"))
    allow = {**stop, "family_id": None, "allow": True}
    assert client.post("/access/override", json=allow, headers=h("sec")).status_code == 409


def test_a_test_scan_does_not_use_the_pass(office):
    client, Session, h = office
    b = h("boss")
    e = client.post("/events", json={"name": "Onam", "venue": "DJ Hall", "starts": "00:00", "ends": "23:59", "day": str(today()), "pass_limit": 5, "approve_all": True}, headers=b).json()["id"]
    wb = Workbook()
    wb.active.append(["Submission Date", "First Name", "Last Name", "Phone Number", "Number of persons"])
    for row in (["x", "Asha", "Nair", "3900 0001", 2], ["x", "Biju", "K", "+973 39000002", 1], ["x", "Again", "", "39000001", 1], ["x", "Bad", "Row", "39000003", 99]):
        wb.active.append(row)
    f = BytesIO()
    wb.save(f)
    r = client.post(f"/events/{e}/import", files={"file": ("r.xlsx", f.getvalue())}, headers=b).json()
    assert (r["added"], r["already"], len(r["problems"])) == (2, 1, 1)
    client.post(f"/events/{e}/issue-all", headers=b)
    p = client.get(f"/events/{e}", headers=b).json()["passes"][0]
    assert p["name"] == "Asha Nair" and p["mobile"] == "97339000001"
    scan = lambda **k: client.post("/access/check", json={"code": p["code"], **k}, headers=b).json()["allowed"]
    assert scan(test=True) and scan(test=True) and scan() and not scan()


def test_birthday_of_a_child_born_on_29_february():
    assert birthday(date(2008, 2, 29), 18) == date(2026, 3, 1)
    assert birthday(date(2008, 12, 23), 18) == date(2026, 12, 23)
