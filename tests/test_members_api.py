from datetime import date
from decimal import Decimal as D

from helpers import headers, user

from app import models as m
from app.services import add_subscription


def make_member(Session, number="10001", name="Rajan Nair", upto=date(2026, 9, 30), cpr="750800123"):
    with Session() as s:
        mem = m.Member(member_number=number, old_member_number="A512", name=name, mobile="+97339001234", cpr=cpr)
        s.add(mem)
        s.flush()
        add_subscription(s, mem, "membership", upto, "test")
        add_subscription(s, mem, "badminton", upto, "test")
        s.commit()


def test_search_by_number_old_number_name_and_mobile(env):
    client, Session = env
    user(Session, "acc", "accounts")
    make_member(Session)
    h = headers(client, "acc")
    for q in ("1000", "a512", "rajan", "9001234"):
        rows = client.get("/members/search", params={"q": q}, headers=h).json()
        assert [r["member_number"] for r in rows] == ["10001"], q
    assert client.get("/members/search", params={"q": "r"}, headers=h).json() == []
    assert client.get("/members/search", params={"q": "zzzz"}, headers=h).json() == []


def test_profile_shows_dues_and_hides_most_of_the_cpr(env):
    client, Session = env
    user(Session, "acc", "accounts")
    make_member(Session)
    r = client.get("/members/10001", headers=headers(client, "acc")).json()
    assert r["cpr_masked"].endswith("123") and "750800" not in r["cpr_masked"]
    assert {s["code"] for s in r["subscriptions"]} == {"membership", "badminton"}
    assert D(r["total_due"]) > 0
    assert client.get("/members/99999", headers=headers(client, "acc")).status_code == 404


def test_preview_saves_nothing(env):
    client, Session = env
    user(Session, "acc", "accounts")
    make_member(Session)
    h = headers(client, "acc")
    r = client.get("/members/10001/payment-preview", params={"months": 2, "codes": "membership,badminton"}, headers=h).json()
    assert r["total"] == "12.100" and r["vat"] == "1.100" and r["amount_due"] == "12.100"
    with Session() as s:
        assert s.query(m.Period).count() == 0 and s.query(m.Payment).count() == 0


def test_payment_numbers_duplicates_and_effect_on_dues(env):
    client, Session = env
    user(Session, "acc", "accounts")
    make_member(Session)
    h = headers(client, "acc")
    body = {"months": 2, "codes": ["membership", "badminton"], "method": "cash"}
    r = client.post("/members/10001/payments", json=body, headers=h)
    assert r.status_code == 201
    out = r.json()
    assert out["receipt_no"].endswith("-000001") and out["amount"] == "12.100"
    assert out["paid_up_to"]["membership"] == "2026-11-30"
    assert client.post("/members/10001/payments", json=body, headers=h).status_code == 409
    assert client.post("/members/10001/payments", json={**body, "force": True}, headers=h).status_code == 201
    assert client.post("/members/10001/payments", json={**body, "method": "gold"}, headers=h).status_code == 422


def test_second_receipt_number_runs_on(env):
    client, Session = env
    user(Session, "acc", "accounts")
    make_member(Session, "10001")
    make_member(Session, "10002", "Anitha George")
    h = headers(client, "acc")
    body = {"months": 1, "codes": ["membership"], "method": "card"}
    a = client.post("/members/10001/payments", json=body, headers=h).json()["receipt_no"]
    b = client.post("/members/10002/payments", json=body, headers=h).json()["receipt_no"]
    assert (a[-6:], b[-6:]) == ("000001", "000002")


def test_roles_decide_who_can_search_and_pay(env):
    client, Session = env
    user(Session, "lib", "library")
    user(Session, "mem", "membership")
    make_member(Session)
    body = {"months": 1, "codes": ["membership"], "method": "cash"}
    assert client.get("/members/search", params={"q": "rajan"}, headers=headers(client, "lib")).status_code == 403
    assert client.get("/members/10001", headers=headers(client, "mem")).status_code == 200
    assert client.post("/members/10001/payments", json=body, headers=headers(client, "mem")).status_code == 403
    assert client.get("/members/10001").status_code == 401


def test_me_lists_permissions_and_the_page_is_served(env):
    client, Session = env
    user(Session, "acc", "accounts")
    me = client.get("/auth/me", headers=headers(client, "acc")).json()
    assert "payments.receive" in me["permissions"] and "users.manage" not in me["permissions"]
    page = client.get("/")
    assert page.status_code == 200 and "BKS Administration" in page.text
    assert client.get("/static/app.js").status_code == 200


def _workbook(rows):
    from io import BytesIO

    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    for r in rows:
        ws.append(r)
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_admin_can_import_an_excel_file_and_others_cannot(env):
    client, Session = env
    user(Session, "boss", "admin")
    user(Session, "acc", "accounts")
    xlsx = _workbook([["Member Number", "Name", "Mobile", "Date Joined", "Last Membership Date"],
                      [20001, "Sample One", "3912 3456", "2015-03-12", "2026-12-31"],
                      [20002, "Sample Two", None, None, "2026-06-30"]])
    files = {"file": ("members.xlsx", xlsx, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}
    assert client.post("/admin/import-members", files=files, headers=headers(client, "acc")).status_code == 403
    r = client.post("/admin/import-members", files=files, headers=headers(client, "boss"))
    assert r.status_code == 200 and r.json()["created"] == 2 and len(r.json()["review"]) == 1
    again = client.post("/admin/import-members", files=files, headers=headers(client, "boss")).json()
    assert again["created"] == 0 and again["skipped_existing"] == 2
    assert client.get("/members/20001", headers=headers(client, "boss")).status_code == 200


def test_import_rejects_wrong_files(env):
    client, Session = env
    user(Session, "boss", "admin")
    h = headers(client, "boss")
    bad = {"file": ("x.xlsx", b"not an excel file", "application/octet-stream")}
    assert client.post("/admin/import-members", files=bad, headers=h).status_code == 422
    wrong = {"file": ("x.xlsx", _workbook([["Something", "Else"], [1, 2]]), "application/octet-stream")}
    assert client.post("/admin/import-members", files=wrong, headers=h).status_code == 422
