from datetime import date, timedelta
from io import BytesIO

import pytest
from openpyxl import load_workbook
from sqlalchemy import select

from app import models as m
from app.api_billing import _step
from app.api_lists import seed_lists
from app.api_members import today
from app.services import add_subscription
from helpers import headers, user


@pytest.fixture
def office(env):
    client, Session = env
    for name, role in (("boss", "admin"), ("acc", "accounts"), ("clerk", "office_staff"), ("desk", "desk"), ("sec", "office_secretary"), ("tre", "treasurer")):
        user(Session, name, role)
    with Session() as s:
        seed_lists(s)
        for n, name in (("10001", "Asha Nair"), ("10002", "Biju Das"), ("10003", "Old Member")):
            x = m.Member(member_number=n, name=name, mobile="+97339000000", status="left" if n == "10003" else "active")
            s.add(x)
            s.flush()
            add_subscription(s, x, "membership", today() + timedelta(days=30), "t")
        s.commit()

    def call(login, verb, path, /, **body):
        return client.request(verb, path, json=body or ({} if verb != "GET" else None), headers=headers(client, login))
    return client, Session, call


def shop(call, name="Sample Trading"):
    return call("acc", "POST", "/parties", kind="company", name=name, cr_number="123-1").json()["id"]


def test_invoice_part_payment_reversal_and_cancel(office):
    client, Session, call = office
    p = shop(call)
    assert call("acc", "POST", "/parties", kind="person", name="sample trading").status_code == 409
    line = {"text": "Stage banner", "quantity": 2, "rate": "50.000", "vat_percent": 10}
    body = dict(party_id=p, invoice_type="Event sponsorship", lines=[line, {"text": "Gift", "rate": "10", "vat_percent": 0}], due_date=str(today() + timedelta(days=10)))
    assert call("clerk", "POST", "/bills", **body).status_code == 403
    b = call("acc", "POST", "/bills", **body).json()
    assert (b["number"], b["untaxed"], b["vat"], b["total"], b["state"]) == (f"INV-{today().year}-000001", "110.000", "10.000", "120.000", "open")
    pay = dict(party_id=p, method="bank", bills=[{"id": b["id"], "amount": "60"}], reference="TT1")
    r = call("clerk", "POST", "/receipts", **pay)
    assert r.status_code == 201
    assert call("clerk", "POST", "/receipts", **pay).status_code == 409  # same again: asks first
    assert call("clerk", "POST", "/receipts", **{**pay, "bills": [{"id": b["id"], "amount": "61"}]}).status_code == 409  # more than is left
    assert call("clerk", "POST", "/receipts", **{**pay, "party_id": shop(call, "Other")}).status_code == 422
    row = call("acc", "GET", "/bills").json()["rows"][0]
    assert (row["balance"], row["state"]) == ("60.000", "part")
    assert call("acc", "POST", f"/bills/{b['id']}/cancel", reason="wrong").status_code == 409
    no = r.json()["receipt_no"]
    t = call("clerk", "GET", f"/receipts/{no}/link").json()["url"].split("t=")[1]
    x = client.get(f"/public/receipts/{no}?t={t}").json()
    assert (x["kind"], x["net"], x["vat"], x["lines"][0]["invoice"]) == ("general", "60.000", "5.000", b["number"])
    assert call("acc", "POST", f"/receipts/{no}/reverse", reason="wrong payer").status_code == 200
    assert call("acc", "GET", "/bills").json()["rows"][0]["balance"] == "120.000"
    assert call("acc", "POST", f"/bills/{b['id']}/cancel", reason="wrong").status_code == 200
    assert call("acc", "GET", "/bills").json()["total"] == 0
    url = b["link"].split("#")[1]
    q = dict(z.split("=") for z in url.split("&"))
    assert client.get(f"/public/documents/invoice/{q['no']}?t={q['t']}").json()["cancelled"]
    assert client.get(f"/public/documents/invoice/{q['no']}?t=x").status_code == 404


def test_recurring_signboard_shows_outstanding_without_an_invoice(office):
    client, Session, call = office
    p = shop(call)
    first = today().replace(day=1) - timedelta(days=70)
    c = dict(party_id=p, invoice_type="Signboard / advertisement", title="Signboard 12", start_date=str(first), every_months=1, amount="25", vat_percent=10)
    assert call("acc", "POST", "/contracts", **c).status_code == 201
    x = call("acc", "GET", "/contracts").json()[0]
    assert x["periods_due"] >= 3 and x["outstanding"] == f"{27.5 * x['periods_due']:.3f}"
    rows = call("acc", "GET", "/bills?show=not_invoiced").json()["rows"]
    assert len(rows) == x["periods_due"] and all(r["number"] is None for r in rows)
    assert call("acc", "GET", "/contracts").json()[0]["periods_due"] == x["periods_due"]  # asking again makes nothing new
    oldest = min(rows, key=lambda r: r["period_from"])
    number = call("acc", "POST", f"/bills/{oldest['id']}/invoice").json()["number"]
    assert number and call("acc", "POST", f"/bills/{oldest['id']}/invoice").json()["number"] == number
    for z in rows[:2]:
        call("acc", "POST", f"/bills/{z['id']}/invoice")
    r = call("clerk", "POST", "/receipts", party_id=p, method="cash", bills=[{"id": z["id"], "amount": z["balance"]} for z in rows[:2]])
    assert r.status_code == 201
    assert call("acc", "GET", "/contracts").json()[0]["periods_due"] == x["periods_due"] - 2
    call("acc", "POST", f"/contracts/{x['id']}/end", last_day=str(today()), reason="board removed")
    assert call("acc", "GET", "/contracts").json()[0]["next"] is None
    ws = load_workbook(BytesIO(client.get("/bills.xlsx?show=all", headers=headers(client, "acc")).content)).active
    assert ws.max_row == len(rows) + 1


def test_period_dates_return_to_the_31st():
    c = m.Contract(start_date=date(2027, 1, 31), every_months=1)
    assert [_step(c, n) for n in range(4)] == [date(2027, 1, 31), date(2027, 2, 28), date(2027, 3, 31), date(2027, 4, 30)]


def test_general_receipt_voucher_and_day_total(office):
    client, Session, call = office
    r = dict(payer_name="Walk-in Person", about="Hall cleaning", amount="11", method="cash")
    assert call("clerk", "POST", "/receipts", **r).status_code == 422  # VAT must be chosen
    assert call("clerk", "POST", "/receipts", **r, vat_percent=10).status_code == 201
    assert call("clerk", "POST", "/receipts", member_number="10001", about="Donation", amount="5", method="cash", vat_percent=0).status_code == 201
    v = dict(pay_to="Electrician", about="Repair", amount="4.5", method="cash")
    assert call("clerk", "POST", "/vouchers", **v).status_code == 403
    a = call("acc", "POST", "/vouchers", **v).json()
    assert a["number"].startswith("PV-") and call("acc", "POST", "/vouchers", **v).status_code == 409
    rows = call("clerk", "GET", "/receipts").json()
    assert [(r["amount"], r["about"]) for r in rows] == [("5.000", "Donation"), ("11.000", "Hall cleaning")]
    call("acc", "POST", f"/vouchers/{call('acc', 'GET', '/vouchers').json()['rows'][0]['id']}/cancel", reason="not done")
    assert call("acc", "GET", "/vouchers").json()["total"] == "0.000"


def test_desk_collection_is_settled_once(office):
    client, Session, call = office
    d = next(x for x in call("desk", "GET", "/desks").json() if x["name"] == "Sadhya")
    assert call("desk", "GET", "/receipts").status_code == 403 and call("desk", "GET", "/members/10001").status_code == 403
    pay = lambda amount, method="cash": call("desk", "POST", f"/desks/{d['id']}/payments", service="Sadhya", name="Guest", amount=amount, method=method)
    no = pay("10").json()["receipt_no"]
    pay("5", "benefitpay")
    assert no.startswith("DSK-") and call("desk", "POST", f"/desks/{d['id']}/payments", service="Other", name="Guest", amount="1").status_code == 422
    assert next(x for x in call("clerk", "GET", "/desks").json() if x["name"] == "Sadhya")["by_method"] == {"cash": "10.000", "benefitpay": "5.000"}
    assert call("desk", "POST", f"/desks/{d['id']}/settle", total="15").status_code == 403
    assert call("sec", "POST", f"/desks/{d['id']}/settle", total="10").status_code == 409
    assert call("sec", "POST", f"/desks/{d['id']}/settle", total="15").json()["payments"] == 2
    assert call("sec", "POST", f"/desks/{d['id']}/settle", total="0").status_code == 409
    assert call("clerk", "GET", "/desks/settlements").json()[0]["total"] == "15.000"
    t = call("desk", "GET", f"/receipts/{no}/link").json()["url"].split("t=")[1]
    x = client.get(f"/public/receipts/{no}?t={t}").json()
    assert (x["kind"], x["name"], x["about"], x["net"]) == ("desk", "Guest", "Sadhya", "10.000")


def test_add_member_requires_what_the_admin_chose(office):
    client, Session, call = office
    basic = {"name": "New Person", "cpr": "900000001", "email": "n@example.com", "mobile": "39000001", "whatsapp": "39000001"}
    r = call("sec", "POST", "/members", **basic)
    assert r.status_code == 422 and "Proposed by" in r.json()["detail"] and "Blood group" not in r.json()["detail"]
    full = {**basic, "date_of_birth": "1980-01-01", "blood_group": "O+", "address_bahrain": "a", "address_india": "b", "emergency_bahrain": "c", "emergency_india": "d",
            "profession": "Medical", "company_name": "Sample Co", "proposed_by": "Asha Nair (10001)", "seconded_by": "Asha Nair (10001)"}
    assert "two different" in call("sec", "POST", "/members", **full).json()["detail"]
    assert "not an active" in call("sec", "POST", "/members", **{**full, "seconded_by": "Old Member (10003)"}).json()["detail"]
    assert "choose a member" in call("sec", "POST", "/members", **{**full, "seconded_by": "Somebody"}).json()["detail"]
    ok = call("sec", "POST", "/members", **{**full, "seconded_by": "Biju Das (10002)"}, joining_fee="20", joining_fee_vat=0)
    assert ok.status_code == 201
    b = call("acc", "GET", "/bills").json()["rows"][0]
    assert b["payer"]["number"] == ok.json()["member_number"] and b["total"] == "20.000" and b["type"] == "Joining fee"
    call("boss", "PUT", "/settings/lists/required", values=[])
    assert call("sec", "POST", "/members", **{**basic, "cpr": "900000002"}).status_code == 201
    assert call("sec", "PUT", "/settings/lists/venue", values=["X"]).status_code == 403
    assert call("boss", "PUT", "/settings/lists/venue", values=["Hall A", " Hall A ", ""]).json()["values"] == ["Hall A"]


def test_associate_members_have_profiles_and_no_membership(office):
    client, Session, call = office
    w = call("sec", "POST", "/members/10001/family", relation="spouse", in_bahrain=False, working=True, company_name="School", interests="Sports", name="Meera Nair", blood_group="B+", profession="Teaching", mobile="39111111").json()["id"]
    call("sec", "POST", "/members/10001/family", relation="child", in_bahrain=False, school="Not at school yet", name="Arjun Nair", date_of_birth=str(today() - timedelta(days=3000)))
    url = "/members/10001/subscriptions"
    assert "cannot take" in call("sec", "POST", url, subscription="membership", start=str(today()), family_id=w).json()["detail"]
    assert call("sec", "POST", url, subscription="badminton", start=str(today()), family_id=w).status_code == 201
    p = call("sec", "GET", f"/family/{w}").json()
    assert p["subscriptions"][0]["name"] == "Badminton" and p["total_due"] == "3.300" and p["can_take"] == []
    assert call("boss", "PUT", "/settings/subscriptions/family", code="membership", on=True).status_code == 422
    call("sec", "PUT", f"/family/{w}", name="Meera R Nair", blood_group="B+", company_name="Sample School", in_bahrain=False, working=True, interests="Sports")
    find = lambda **k: call("sec", "POST", "/members/find", **k).json()
    assert find()["total"] == 3 and find(who="associate")["total"] == 2 and find(who="all")["total"] == 5
    r = find(who="spouse", subscription="badminton")["rows"][0]
    assert (r["name"], r["main_member"], r["category"], r["company_name"], r["amount_due"], r["family_id"]) == (
        "Meera R Nair", "Asha Nair", "Associate member (spouse)", "Sample School", "3.300", w)
    assert find(who="all", pick={"blood_group": "B+"})["total"] == 1 and find(who="member", subscription="badminton")["total"] == 0
    assert call("sec", "GET", "/members/10001").json()["subscriptions"][1]["name"] == "Badminton - Meera R Nair"
    ws = load_workbook(BytesIO(client.post("/members/export", json={"keys": [f"F{w}"], "columns": ["category", "main_member", "name"]}, headers=headers(client, "sec")).content)).active
    assert [c.value for c in ws[2]] == ["Associate member (spouse)", "Asha Nair", "Meera R Nair"]


def test_stopped_subscription_makes_no_new_months(office):
    client, Session, call = office
    call("sec", "POST", "/members/10002/subscriptions", subscription="badminton", start=str(today() - timedelta(days=40)))
    due = lambda: next(x for x in call("sec", "GET", "/members/10002").json()["subscriptions"] if x["code"] == "badminton")
    assert due()["due_now"] == "6.600"
    assert call("sec", "POST", "/members/10002/subscriptions/stop", code="membership", last_day=str(today())).status_code == 409
    assert call("sec", "POST", "/members/10002/subscriptions/stop", code="badminton", last_day=str(today())).status_code == 200
    with Session() as s:
        from app.services import accrue_all
        accrue_all(s, today() + timedelta(days=200))
        sub = s.scalar(select(m.MemberSubscription).where(m.MemberSubscription.ended_on.is_not(None)))
        assert len(sub.periods) == 2
        s.rollback()
    pay = call("clerk", "POST", "/members/10002/payments", months=12, codes=["badminton"], method="cash")
    assert pay.json()["amount"] == "6.600"  # only what is left
    assert call("clerk", "GET", "/members/10002/payment-preview?months=1&codes=badminton").status_code == 422
    again = lambda d: call("sec", "POST", "/members/10002/subscriptions", subscription="badminton", start=str(d)).status_code
    assert again(today()) == 409 and again(today() + timedelta(days=60)) == 201 and again(today() + timedelta(days=90)) == 409
