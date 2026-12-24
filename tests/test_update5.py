import io
import json
from datetime import date, timedelta
from decimal import Decimal as D

import pytest
from openpyxl import Workbook, load_workbook
from sqlalchemy import select

from app import mailer, messaging as g, models as m
from app.access_rules import gate_list
from app.api_ledgers import seed_ledgers
from app.api_lists import seed_lists
from app.api_members import today
from app.api_tally import entries, ledgers
from app.services import outstanding, paid_up_to
from helpers import headers, user
from test_office import person

EV = {"venue": "DJ Hall", "starts": "00:00", "ends": "23:59"}


@pytest.fixture
def office(env):
    client, Session = env
    for name, role in (("boss", "admin"), ("clerk", "office_staff"), ("tre", "treasurer"), ("osec", "office_secretary"), ("desk", "desk"), ("mem", "membership"), ("guard", "security")):
        user(Session, name, role)
    with Session() as s:
        seed_lists(s)
        seed_ledgers(s)
        s.commit()
    token = {}

    def call(who, method, path, /, **body):
        if who not in token:
            token[who] = headers(client, who)
        return client.request(method, path, json=body or None, headers=token[who])
    return client, Session, call


def bank(call, name="BBK Welfare", **more):
    return call("tre", "POST", "/ledgers", name=name, kind="bank", purpose="Welfare fund", **more).json()["id"]


def test_split_payment_everywhere(office):
    client, Session, call = office
    person(Session, "1", 2)
    b = bank(call)
    pay = lambda parts, **k: call("clerk", "POST", "/members/1/payments", months=1, codes=["membership"], parts=parts, **k)
    assert pay([{"method": "cash", "amount": "1"}, {"method": "benefitpay", "amount": "1"}]).status_code == 422
    assert pay([{"method": "cash", "amount": "1"}, {"method": "cash", "amount": "1.750"}]).status_code == 422
    assert pay([{"method": "bank", "account_id": 9999}]).status_code == 422
    r = pay([{"method": "cash", "amount": "1"}, {"method": "bank", "amount": "1.750", "account_id": b}])
    assert r.status_code == 201 and r.json()["method"] == "Cash 1.000 + Bank transfer 1.750"
    no = r.json()["receipt_no"]
    assert call("clerk", "PUT", f"/receipts/{no}/how", parts=[{"method": "card"}]).status_code == 403
    with Session() as s:
        e = entries(s, today(), today())[0]
        assert e["money"] == {"method:cash": D("1.000"), f"ledger:{b}": D("1.750")} and sum(e["parts"].values()) == D("2.750")
    call("tre", "PUT", f"/receipts/{no}/how", parts=[{"method": "card"}])
    assert call("clerk", "GET", "/receipts?kind=subscription").json()[0]["method_text"] == "Card"
    call("tre", "PUT", f"/receipts/{no}/how", parts=[{"method": "cash", "amount": "2"}, {"method": "benefitpay", "amount": "0.750"}])
    call("tre", "POST", f"/receipts/{no}/reverse", reason="wrong")
    assert call("tre", "PUT", f"/receipts/{no}/how", parts=[{"method": "card"}]).status_code == 409
    with Session() as s:
        total = {}
        for e in entries(s, today(), today()):
            for k, v in (*e["money"].items(), *e["parts"].items()):
                total[k] = total.get(k, 0) + v
        assert set(total.values()) == {D(0)}


def test_receipt_needs_the_invoice_and_keeps_its_ledger(office):
    client, Session, call = office
    p = call("tre", "POST", "/parties", kind="company", name="Sign Co").json()["id"]
    fund = call("tre", "POST", "/ledgers", name="General function", kind="income").json()["id"]
    call("tre", "POST", "/contracts", party_id=p, invoice_type="Other", title="Board 1", start_date=str(today()), every_months=1, amount="10", vat_percent=10, ledger_id=fund)
    b = call("tre", "GET", "/bills").json()["rows"][0]
    body = dict(party_id=p, bills=[{"id": b["id"], "amount": "11"}], method="cash")
    assert "Create the invoice first" in call("clerk", "POST", "/receipts", **body).json()["detail"]
    assert call("tre", "POST", f"/bills/{b['id']}/invoice").status_code == 200
    no = call("clerk", "POST", "/receipts", **body).json()["receipt_no"]
    with Session() as s:
        assert entries(s, today(), today())[0]["parts"] == {f"ledger:{fund}": D("10.000"), "vat": D("1.000")}
    other = call("tre", "POST", "/ledgers", name="Building fund", kind="income").json()["id"]
    assert call("tre", "PUT", f"/receipts/{no}/how", ledger_id=other).status_code == 200
    call("tre", "PUT", f"/ledgers/{other}", name="Building fund A/c", kind="income")
    with Session() as s:
        e = entries(s, today(), today())[0]
        assert ledgers(s)[f"ledger:{other}"] == "Building fund A/c" and f"ledger:{other}" in e["parts"]
    r = call("clerk", "POST", "/receipts", payer_name="Walk in", about="Donation", amount="5", vat_percent=0, method="cash", ledger_id=fund)
    assert r.status_code == 201
    assert call("clerk", "GET", "/receipts").json()[0]["ledger"] == "General function"
    assert call("clerk", "POST", "/ledgers", name="X1", kind="income").status_code == 403


def test_renamed_starting_ledger_and_upload(office):
    client, Session, call = office
    rows = {x["name"]: x for x in call("tre", "GET", "/ledgers").json()["rows"]}
    assert rows["Cash-in-hand"]["kind"] == "cash" and "Subscription" in rows
    call("tre", "PUT", f"/ledgers/{rows['Cash-in-hand']['id']}", name="Cash", kind="cash")
    call("tre", "PUT", f"/ledgers/{rows['Subscription']['id']}", name="Members subscription", kind="income")
    with Session() as s:
        assert ledgers(s)["method:cash"] == "Cash" and ledgers(s)["charge:Membership Subscription"] == "Members subscription"
    f = xlsx([["BKS"], ["Particulars", "Under"], ["NBB Current", "Bank Accounts"], ["Cash", "Cash-in-hand"], ["Hall rent", "Indirect Incomes"], ["Grand Total", ""]])
    r = client.post("/ledgers/import", files={"file": ("l.xlsx", f)}, headers=headers(client, "tre")).json()
    assert r == {"added": 2}


def xlsx(rows):
    wb = Workbook()
    for r in rows:
        wb.active.append(r)
    f = io.BytesIO()
    wb.save(f)
    return f.getvalue()


def test_desk_window_with_member_discount(office):
    client, Session, call = office
    person(Session, "1", 0)
    person(Session, "2", 0, status="on_hold")
    d = next(x for x in call("desk", "GET", "/desks").json() if x["name"] == "Sadhya")
    cfg = {"quantity": True, "member": True, "discount": True, "percent": "50", "max_qty": 3, "per": "day", "several": True, "items": {"Sadhya": {"price": "4", "discount": True}, "Payasam": {"price": None, "discount": False}}}
    save = lambda who, **c: call(who, "PUT", f"/desks/{d['id']}", name="Sadhya", services=["Sadhya", "Payasam"], config={**cfg, **c})
    assert save("osec").status_code == 403 and save("boss", percent="0").status_code == 422 and save("boss").status_code == 200
    url = f"/desks/{d['id']}"
    items = [{"name": "Sadhya", "quantity": 5}, {"name": "Payasam", "quantity": 2, "amount": "3"}]
    assert call("desk", "POST", url + "/quote", items=items).json()["total"] == "23.000"
    q = call("desk", "POST", url + "/quote", items=items, member_number="1").json()
    assert (q["total"], q["discount"], q["member_name"]) == ("17.000", "6.000", "Sample")
    assert call("desk", "POST", url + "/payments", items=items, member_number="1", total="16").status_code == 409
    assert call("desk", "POST", url + "/payments", items=items, member_number="2").status_code == 409
    r = call("desk", "POST", url + "/payments", items=items, member_number="1", total="17", parts=[{"method": "cash", "amount": "10"}, {"method": "benefitpay", "amount": "7"}]).json()
    assert call("desk", "POST", url + "/quote", items=[{"name": "Sadhya", "quantity": 1}], member_number="1").json()["total"] == "4.000"  # the limit of the day is used
    assert call("desk", "GET", "/desks").json()[2]["by_method"] == {"cash": "10.000", "benefitpay": "7.000"}
    call("tre", "POST", f"/receipts/{r['receipt_no']}/reverse", reason="wrong")
    assert call("desk", "POST", url + "/quote", items=[{"name": "Sadhya", "quantity": 1}], member_number="1").json()["total"] == "2.000"
    assert call("desk", "GET", "/desks").json()[2]["by_method"] == {"cash": "0.000", "benefitpay": "0.000"}
    with Session() as s:  # a desk receipt of a member is not a subscription payment
        assert outstanding(s, s.scalar(select(m.Member).where(m.Member.member_number == "1")), today())["total"] > 0


def test_padasala_asks_the_month_and_settles_to_one_entry(office):
    client, Session, call = office
    d = next(x for x in call("desk", "GET", "/desks").json() if x["name"] == "Padasala")
    assert d["config"]["month"]
    pay = lambda **k: call("desk", "POST", f"/desks/{d['id']}/payments", service="Padasala", name="Parent", amount="5", **k)
    assert pay().status_code == 422
    assert pay(month="2026-12").status_code == 201
    assert call("desk", "GET", "/desks/payments").json()[0]["about"] == "Padasala (December 2026)"
    call("osec", "POST", f"/desks/{d['id']}/settle", total="5")
    with Session() as s:
        e = entries(s, today(), today())
        assert len(e) == 1 and e[0]["money"] == {"method:cash": D(5)} and e[0]["parts"] == {"desk:Padasala": D(5)}


def test_family_questions(office):
    client, Session, call = office
    person(Session, "1", 0)
    add = lambda **k: call("mem", "POST", "/members/1/family", **k)
    wife = dict(relation="spouse", name="Wife")
    assert "Areas of interest" in add(**wife, in_bahrain=False, working=False).json()["detail"]
    assert "CPR" in add(**wife, in_bahrain=True, working=False, interests="Sports").json()["detail"]
    assert "Company" in add(**wife, in_bahrain=False, working=True, interests="Sports").json()["detail"]
    f = add(**wife, in_bahrain=False, cpr="1", working=False, company_name="Old Co", interests="Sports").json()["id"]
    p = call("mem", "GET", f"/family/{f}").json()
    assert p["cpr"] is None and p["company_name"] is None
    kid = lambda years, **k: add(relation="child", name=f"Kid {years}", in_bahrain=False, date_of_birth=str(today() - timedelta(days=int(365.25 * years))), **k)
    assert "School" in kid(10).json()["detail"]
    assert kid(25.5, school="College").status_code == 201 and kid(26.2, school="College").status_code == 422


def test_member_number_and_subscription_correction(office):
    client, Session, call = office
    person(Session, "1", 3)
    person(Session, "9", 0)
    assert call("mem", "PUT", "/members/1/details", member_number="5").status_code == 403
    assert call("osec", "PUT", "/members/1/details", member_number="9").status_code == 409
    assert call("osec", "PUT", "/members/1/details", member_number="5").json()["member_number"] == "5"
    assert call("osec", "GET", "/members/5/details").json()["member_number"] == "5"
    fix = lambda who="boss", **k: call(who, "PUT", "/members/5/subscriptions", code="membership", reason="old record", **k)
    till = today() + timedelta(days=10)
    assert fix("osec", paid_up_to=str(till)).status_code == 403
    assert fix(paid_up_to=str(till)).status_code == 200
    m5 = call("boss", "GET", "/members/5").json()
    assert m5["total_due"] == "0.000" and m5["subscriptions"][0]["paid_up_to"] == str(till)
    fix(paid_up_to=str(today() - timedelta(days=40)))
    assert call("boss", "GET", "/members/5").json()["total_due"] == "5.500"
    no = call("clerk", "POST", "/members/5/payments", months=2, codes=["membership"], method="cash").json()["receipt_no"]
    assert "Return that receipt first" in fix(paid_up_to=str(today() - timedelta(days=60))).json()["detail"]
    call("tre", "POST", f"/receipts/{no}/reverse", reason="wrong")
    assert fix(paid_up_to=str(today() - timedelta(days=60))).status_code == 200
    r = call("boss", "GET", "/members/5").json()
    assert r["subscriptions"][0]["paid_up_to"] == str(today() - timedelta(days=60)) and D(r["total_due"]) == D("5.500")
    with Session() as s:
        x = s.scalar(select(m.Member).where(m.Member.member_number == "5"))
        assert paid_up_to(x.subscriptions[0]) == today() - timedelta(days=60)


def test_subscription_names(office):
    client, Session, call = office
    t = next(x for x in call("boss", "GET", "/settings/subscriptions").json() if x["code"] == "badminton")
    c = t["charges"][0]
    call("boss", "PUT", "/settings/subscriptions/badminton", name="Badminton court", charges=[{"id": c["id"], "name": "Court fee", "ledger": "Court income"}])
    with Session() as s:
        have = ledgers(s)
        assert have["charge:Court fee"] == "Court income" and have["charge:Badminton"] == "Badminton Subscription"
    assert call("boss", "PUT", "/settings/subscriptions/family", code="badminton", on=False).status_code == 200
    assert call("boss", "POST", f"/settings/rates/{c['rates'][0]['id']}/remove").status_code == 409


def upload(client, path, rows, **data):
    return client.post("/admin/import/" + path, files={"file": ("x.xlsx", xlsx(rows))}, data=data, headers=headers(client, "boss"))


def test_import_with_matching(office):
    client, Session, call = office
    rows = [["Name", "Member Number", "CPR No.", "Mobile", "Last Membership Date", "Name", "Proposed By", "Wife Name", "Child 1 name", "Child 1 date of birth", "Extra"],
            ["Asha", 101, 800101111, 39000001, date(2026, 11, 30), "Ravi", 7, "Bina", "Kid", date(2015, 5, 1), "x"],
            ["Too Old Child", 102, 800101112, 39000002, date(2026, 11, 30), None, None, None, "Elder", date(1990, 5, 1), None], ["No number", None, None, None, None, None, None, None, None, None, None]]
    r = upload(client, "read", rows, kind="members").json()
    g_ = r["guess"]
    assert g_["name"] == "Name" and g_["proposed_by"] == "Name.1" and g_["spouse_name"] == "Wife Name" and g_["child1_dob"] == "Child 1 date of birth" and "Extra" not in g_.values()
    go = lambda rows, kind="members", match=g_, **k: upload(client, "run", rows, kind=kind, matching=json.dumps(match), **k).json()
    r = go(rows)
    assert (r["created"], r["family"], len(r["problems"]), r["applied"]) == (2, 2, 2, False)
    with Session() as s:
        assert s.scalar(select(m.Member.id)) is None
    go(rows, apply="true")
    x = call("boss", "GET", "/members/101").json()
    assert x["subscriptions"][0]["paid_up_to"] == "2026-11-30" and {f["name"] for f in call("boss", "GET", "/members/101/family").json()} == {"Bina", "Kid"}
    assert call("boss", "GET", "/members/101/details").json()["proposed_by"] == "Ravi (7)"
    rows[1][3], rows[1][4], rows[1][0] = 39000009, date(2026, 12, 31), None
    r = go(rows, apply="true", mode="update")
    assert (r["created"], r["updated"], r["family"]) == (0, 1, 0)
    x = call("boss", "GET", "/members/101").json()
    assert x["mobile"] == "+97339000009" and x["name"] == "Asha" and x["subscriptions"][0]["paid_up_to"] == "2026-12-31"
    # family rows under their member, as Odoo writes them
    fam = [["Main member", "Relation", "Name", "Birthday"], [102, "Wife", "Mini", None], [None, "Son", "Appu", date(2018, 1, 1)], [None, "Uncle", "Nobody", None], [555, "Son", "Lost", None]]
    r = go(fam, "family", {"member_number": "Main member", "relation": "Relation", "name": "Name", "dob": "Birthday"}, apply="true")
    assert r["family"] == 2 and len(r["problems"]) == 2
    # old payments: only information, plus the paid-up-to date
    old = [["Number", "Partner", "Invoice Date", "Total", "Till"], ["INV/1", 102, date(2026, 11, 1), 2.75, date(2026, 11, 30)], ["INV/2", 102, date(2026, 12, 1), 2.75, date(2026, 12, 31)]]
    match = {"number": "Number", "member_number": "Partner", "invoice_date": "Invoice Date", "amount": "Total", "paid_till": "Till"}
    assert go(old, "payments", match, apply="true")["created"] == 2
    old[1][2] = date(2026, 11, 2)
    assert go(old, "payments", match, apply="true", mode="update")["updated"] == 1
    p = call("boss", "GET", "/admin/import/old-payments/102").json()
    assert {x["invoice_date"] for x in p} == {"2026-11-02", "2026-12-01"} and call("boss", "GET", "/members/102").json()["subscriptions"][0]["paid_up_to"] == "2026-12-31"
    assert call("boss", "GET", "/receipts?kind=all").json() == []


def test_event_over_two_days_and_form(office):
    client, Session, call = office
    add = lambda **k: call("osec", "POST", "/events", **{"name": "Night", "day": str(today()), "end_day": str(today() + timedelta(days=1)), "venue": "DJ Hall", "starts": "20:00", "ends": "01:00", **k})
    assert call("osec", "POST", "/events", name="No hall", day=str(today()), starts="10:00", ends="11:00").status_code == 422
    form = {"open": True, "fields": [{"label": "Food", "type": "choice", "choices": ["Veg", "Non veg"], "required": True}]}
    e = add(form=form, entry="reg_members").json()["id"]
    assert add(name="Clash", day=str(today() + timedelta(days=1)), end_day=None, starts="00:30", ends="02:00").status_code == 409
    assert add(name="Free", day=str(today() + timedelta(days=1)), end_day=None, starts="01:00", ends="02:00").status_code == 201
    assert add(name="Back", ends="19:00", end_day=None).status_code == 422
    person(Session, "1", 0)
    link = call("osec", "GET", f"/events/{e}").json()["form_link"].split("&t=")[1]
    assert client.get(f"/public/register/{e}?t=bad").status_code == 404 and client.get(f"/public/register/{e}?t={link}").json()["members_only"]
    reg = lambda **b: client.post(f"/public/register/{e}?t={link}", json={"name": "Guest", "mobile": "39000000", **b})
    assert reg(answers={"Food": "Veg"}).status_code == 422 and reg(member_number="1").status_code == 422
    assert reg(member_number="1", mobile="39999999", answers={"Food": "Veg"}).status_code == 422
    assert reg(member_number="1", answers={"Food": "Meat"}).status_code == 422
    assert reg(member_number="1", answers={"Food": "Veg"}).status_code == 201 and reg(member_number="1", answers={"Food": "Veg"}).status_code == 409
    p = call("osec", "GET", f"/events/{e}").json()["passes"][0]
    assert (p["name"], p["member_number"], p["answers"]) == ("Sample", "1", {"Food": "Veg"})
    book = load_workbook(io.BytesIO(call("osec", "GET", f"/events/{e}/list.xlsx").content)).active
    assert [c.value for c in book[1]][-1] == "Food" and [c.value for c in book[2]][-1] == "Veg"


def test_entry_modes(office):
    client, Session, call = office
    person(Session, "1", 0)
    person(Session, "2", 0)
    with Session() as s:
        ids = dict(s.execute(select(m.Member.member_number, m.Member.id)).all())
        s.add_all([m.MemberCard(member_id=ids["1"], code="1" * 18), m.MemberCard(member_id=ids["2"], code="1" + "2" * 17)])
        s.commit()
    e = call("osec", "POST", "/events", name="Onam", day=str(today()), entry="guests_members", approve_all=True, reentry=True, **EV).json()["id"]
    call("osec", "POST", f"/events/{e}/registrations", name="Guest", mobile="39111111")
    call("osec", "POST", f"/events/{e}/registrations", name="xx", mobile="39222222", member_number="1")
    call("osec", "POST", f"/events/{e}/issue-all")
    codes = {p["name"]: p["code"] for p in call("osec", "GET", f"/events/{e}").json()["passes"]}
    cards = {"member 1": "1" * 18, "member 2": "1" + "2" * 17, "guest pass": codes["Guest"], "member pass": codes["Sample"]}
    call("osec", "PUT", "/access/grace", days=60)
    want = {"members": {"member 1", "member 2"}, "guests_members": set(cards), "guests": {"member 1", "guest pass", "member pass"}, "reg_members": {"member 1", "member pass"}}
    door = call("osec", "POST", "/access/devices", name="Hall door", kind="door", practice=True).json()["id"]
    for mode, who in want.items():
        assert call("osec", "PUT", "/access/mode", mode=mode, device_id=door).status_code == 200
        assert {k for k, c in cards.items() if call("guard", "POST", "/access/check", code=c, device_id=door).json()["allowed"]} == who, mode
        with Session() as s:  # what the real door would hold is the same
            assert {k for k, c in cards.items() if c in {p["card"] for p in gate_list(s, today(), mode)[0]}} == who, mode
        call("osec", "PUT", "/access/mode", mode=mode)
        assert {k for k, c in cards.items() if call("guard", "POST", "/access/check", code=c).json()["allowed"]} == who, mode
    call("osec", "PUT", "/access/mode", mode="guests_members")
    ev = {k: call("osec", "GET", f"/events/{e}").json()[k] for k in ("name", "day", "venue", "starts", "ends", "reentry")}
    call("osec", "PUT", f"/events/{e}", **ev, entry="members")
    assert call("guard", "POST", "/access/check", code=codes["Guest"], event_id=e).json()["reason"] == "Members only"
    assert call("guard", "PUT", "/access/mode", mode="members").status_code == 403


def test_messages_switches_and_profile_reminders(office, monkeypatch):
    client, Session, call = office
    monkeypatch.setattr(mailer, "ready", lambda: True)
    monkeypatch.setattr("app.api_messages.send_now", lambda: None)
    person(Session, "1", 2, email="a@example.com")
    texts = {t["key"] for t in call("boss", "GET", "/messages/settings").json()["texts"]}
    assert texts == {"due", "receipt", "welcome", "issue", "return", "code", "profile"}
    assert call("tre", "POST", "/messages/profile").json() == {"queued": 1} and call("tre", "POST", "/messages/profile").json() == {"queued": 0}
    with Session() as s:
        body = s.scalar(select(m.Message.body).where(m.Message.kind == "profile"))
        assert "- CPR number" in body and "- Mobile number" not in body and "[" not in body
    call("boss", "PUT", "/messages/settings", msg_due_on=0, msg_profile_on=0, msg_code_on=0)
    assert call("tre", "POST", "/messages/reminders", months=1).status_code == 409 and call("tre", "POST", "/messages/profile").status_code == 409
    sent = []
    monkeypatch.setattr("app.api_me.send_mail", lambda *a: sent.append(a))
    assert "ask the BKS office" in client.post("/member-app/request", json={"email": "a@example.com"}).json()["message"] and not sent
    call("boss", "PUT", "/messages/settings", msg_code_on=1)
    call("boss", "PUT", "/messages/texts/code", subject="Code", body="Use [code] now")
    client.post("/member-app/request", json={"email": "a@example.com"})
    assert sent[0][1] == "Code" and sent[0][2].startswith("Use ") and sent[0][2][4:10].isdigit()
