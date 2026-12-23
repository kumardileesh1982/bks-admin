from datetime import date, timedelta
from io import BytesIO

import pytest
from openpyxl import Workbook, load_workbook
from sqlalchemy import select

from app import mailer, models as m
from app.api_members import today
from app.services import add_subscription
from helpers import headers, user


@pytest.fixture
def desk(env):
    client, Session = env
    for name, role in (("boss", "admin"), ("lib", "library"), ("clerk", "office_staff"), ("sec", "office_secretary")):
        user(Session, name, role)
    with Session() as s:
        for n, name, status in (("10001", "Asha Nair", "active"), ("10002", "Biju Das", "on_hold"), ("10003", "Asha Menon", "active")):
            s.add(m.Member(member_number=n, old_member_number="D" + n[-3:], name=name, mobile="+9733900" + n[-4:], status=status, email=f"{n}@example.com"))
        for i in range(6):
            s.add(m.Book(barcode=f"MUB{i}", name=f"Novel {i}", author="Writer", category="NOVEL" if i < 4 else "ENGLISH", book_no="N1" if i < 2 else f"N{i}", issued=i == 5, labelled=i % 2 == 0))
        s.commit()
        ids = dict(s.execute(select(m.Member.member_number, m.Member.id)).all())
    return client, Session, lambda n: headers(client, n), ids


def test_issue_return_receipts_and_limits(desk):
    client, Session, h, ids = desk
    b, a = h("lib"), ids["10001"]
    send = lambda path, **k: client.post("/library" + path, json=k, headers=b)
    r = send("/issue", id=a, barcodes=["MUB0", "MUB2"]).json()
    assert r["no"].startswith("LI-") and [x["due"] for x in r["lines"]] == [str(today() + timedelta(days=14))] * 2 and len(r["left"]) == 2
    assert send("/issue", id=a, barcodes=["MUB1", "MUB3"]).status_code == 409  # limit is three
    assert send("/issue", id=ids["10003"], barcodes=["MUB1", "MUB0"]).status_code == 409  # one is out: nothing is saved
    assert client.get("/library/person", params={"id": ids["10003"]}, headers=b).json()["loans"] == []
    assert client.get("/library/match?key=mub1", headers=b).json()[0]["issued"] is False
    assert send("/issue", id=ids["10002"], barcodes=["MUB1"]).status_code == 409  # on hold
    assert send("/issue", id=a, barcodes=["MUB1"], issued_on=str(today() + timedelta(days=1))).status_code == 422
    assert client.get("/library/on-loan?barcode=MUB0", headers=b).json()["person"]["number"] == "10001"
    assert send("/return", id=ids["10003"], barcodes=["MUB0"]).status_code == 409  # not hers
    back = send("/return", id=a, barcodes=["MUB0"]).json()
    assert back["no"].startswith("LR-") and [x["barcode"] for x in back["left"]] == ["MUB2"]
    assert client.get(f"/library/receipts/{r['no']}", headers=b).json()["lines"] == r["lines"]
    assert len(client.get("/library/transactions?q=asha", headers=b).json()) == 2
    assert len(client.get("/library/transactions?kind=return&q=novel 0", headers=b).json()) == 1


def test_late_books_reports_and_changed_rules(desk):
    client, Session, h, ids = desk
    b, past = h("lib"), today() - timedelta(days=20)
    client.post("/library/issue", json={"id": ids["10001"], "barcodes": ["MUB0"], "issued_on": str(past)}, headers=b)
    client.put("/settings/general", json={"library_days": "30"}, headers=h("boss"))
    due = client.get("/library/reports/due", headers=b).json()  # the old due date stays
    assert due["total"] == 1 and due["rows"][0][8] == 6
    assert client.get("/library/reports/due", params={"cutoff": str(today() - timedelta(days=6))}, headers=b).json()["total"] == 0
    r = client.post("/library/return", json={"id": ids["10001"], "barcodes": ["MUB0"]}, headers=b).json()
    assert r["lines"][0]["late"] == 6
    for name in ("due", "out", "members", "register", "top", "category"):
        x = client.get(f"/library/reports/{name}", headers=b).json()
        ws = load_workbook(BytesIO(client.get(f"/library/reports/{name}?file=true", headers=b).content)).active
        assert [c.value for c in ws[1]] == x["head"] and ws.max_row == x["total"] + 1


def test_book_from_the_old_software_without_a_borrower(desk):
    client, Session, h, ids = desk
    b = h("lib")
    assert client.get("/library/on-loan?barcode=MUB5", headers=b).json() == {"person": None, "issued": True, "name": "Novel 5"}
    assert client.post("/library/found", json={"barcodes": ["MUB5"]}, headers=b).status_code == 200
    assert client.post("/library/issue", json={"id": ids["10001"], "barcodes": ["MUB5"]}, headers=b).status_code == 200
    assert client.post("/library/found", json={"barcodes": ["MUB5"]}, headers=b).status_code == 409


def test_find_people_by_scan_and_books_with_filters(desk):
    client, Session, h, ids = desk
    b = h("lib")
    scan = lambda c, **k: client.get("/library/scan-person", params={"code": c, **k}, headers=b)
    with Session() as s:
        s.add(m.MemberCard(member_id=ids["10001"], code="1" * 18))
        s.add(m.FamilyMember(member_id=ids["10001"], relation="spouse", name="W", code="2" * 18))
        s.commit()
    for code in ("10001", "d001", "39000001", "1" * 18, "2" * 18):
        assert scan(code).json()["number"] == "10001", code
    assert scan("nobody").status_code == 404
    assert [p["name"] for p in client.get("/library/people?q=asha", headers=b).json()] == ["Asha Menon", "Asha Nair"]
    cat = lambda **k: client.get("/library/catalogue", params=k, headers=b).json()["total"]
    assert (cat(), cat(q="novel 3"), cat(category="NOVEL"), cat(status="issued"), cat(label="no"), cat(category="ENGLISH", status="available")) == (6, 1, 4, 1, 3, 1)
    codes = client.get("/library/catalogue/barcodes?category=NOVEL", headers=b).json()
    ws = load_workbook(BytesIO(client.post("/library/catalogue/export", json={"barcodes": codes}, headers=b).content)).active
    assert ws.max_row == 5


def test_receipt_email(desk, monkeypatch):
    client, Session, h, ids = desk
    b = h("lib")
    no = client.post("/library/issue", json={"id": ids["10001"], "barcodes": ["MUB0"]}, headers=b).json()["no"]
    url = f"/library/receipts/{no}/email"
    assert client.post(url, json={"to": "a@b.com"}, headers=b).status_code == 409  # mail account not set
    sent = []
    monkeypatch.setattr(mailer, "ready", lambda: True)
    monkeypatch.setattr(mailer, "send", lambda *a: sent.append(a))
    assert client.post(url, json={"to": "a@b.com, c@d.com"}, headers=b).status_code == 422
    assert client.post(url, json={"to": "a@b.com"}, headers=b).status_code == 200
    assert sent[0][0] == "a@b.com" and "return by" in sent[0][2]


def test_library_login_cannot_reach_member_lists(desk):
    client, Session, h, ids = desk
    assert client.post("/members/find", json={}, headers=h("lib")).status_code == 403
    assert client.post("/members/export", json={"keys": ["M1"], "columns": ["name"]}, headers=h("lib")).status_code == 403
    assert client.post("/members/export", json={"keys": ["M1"], "columns": ["name"]}, headers=h("clerk")).status_code == 403


@pytest.fixture
def people(env):
    client, Session = env
    user(Session, "boss", "admin")
    user(Session, "clerk", "office_staff")
    user(Session, "gs", "general_secretary")
    with Session() as s:
        for i in range(60):
            x = m.Member(member_number=str(100 + i), name=f"Member {i:02d}", cpr=f"{i:09d}", profession=["Engineer", "engineer", "Doctor"][i % 3], blood_group="O+" if i % 2 else None,
                         date_of_birth=date(today().year - 20 - i, 1, 1), date_joined=date(2020, 1, 1 + i % 28), status="left" if i == 59 else "active",
                         extra={"interests": "Sports, Arts" if i % 4 == 0 else "Arts", "vehicles": "123 456" if i == 5 else None})
            s.add(x)
            s.flush()
            add_subscription(s, x, "membership", today() + timedelta(days=10) if i % 2 else today() - timedelta(days=100), "t")
        s.add(m.FamilyMember(member_id=1, relation="child", name="Little One", code="F1", date_of_birth=date(2020, 1, 1)))
        s.commit()
    h = headers(client, "boss")
    return client, h, lambda **k: client.post("/members/find", json=k, headers=h).json(), headers(client, "gs"), headers(client, "clerk")


def test_member_filters(people):
    client, h, find, gs, clerk = people
    r = find()
    assert r["total"] == 60 and len(r["rows"]) == 50 and len(r["keys"]) == 60 and len(find(page=1)["rows"]) == 10
    assert find(status="left")["total"] == 1
    assert find(dues="due")["total"] == 30 and find(dues="three")["total"] == 30 and find(dues="clear")["total"] == 30
    assert find(pick={"profession": "ENGINEER"})["total"] == 40  # capital letters do not matter
    assert find(pick={"interests": "sports"})["total"] == 15
    assert find(pick={"blood_group": "-"})["total"] == 30 and find(pick={"blood_group": "O+", "profession": "Doctor"})["total"] == 10
    assert find(q="little one")["rows"][0]["member_number"] == "100" and find(q="123456")["rows"][0]["member_number"] == "105" and find(q="member 07")["total"] == 1
    assert find(has="children")["total"] == 1 and find(missing="email")["total"] == 60
    assert find(age_from=20, age_to=24)["total"] == 5
    assert find(subscription="badminton")["total"] == 0 and find(subscription="no:badminton")["total"] == 60
    assert find(paid_to=str(today()))["total"] == 30
    assert float(find(sort="amount_due")["rows"][0]["amount_due"]) > 0
    cats = {c["key"]: c for c in client.get("/members/categories", headers=h).json()}
    assert [(v["value"], v["count"]) for v in cats["profession"]["values"]] == [("Doctor", 20), ("Engineer", 40)]
    assert cats["blood_group"]["blank"] == 30 and client.post("/members/find", json={"pick": {"cpr": "1"}}, headers=h).status_code == 422


def test_member_export_and_who_may(people):
    client, h, find, gs, clerk = people
    body = {"keys": ["M6", "M1"], "columns": ["name", "cpr", "amount_due", "children"]}
    ws = load_workbook(BytesIO(client.post("/members/export", json=body, headers=h).content)).active
    assert [[c.value for c in r] for r in ws] == [["Name", "Amount due (BD)", "CPR", "Children"], ["Member 05", 0, "000000005", None], ["Member 00", 11, "000000000", "Little One"]]
    ws = load_workbook(BytesIO(client.post("/members/export", json=body, headers=gs).content)).active
    assert "CPR" not in [c.value for c in ws[1]]  # only roles that edit members get the CPR
    assert client.post("/members/find", json={"q": "000000005"}, headers=gs).json()["total"] == 0
    assert client.post("/members/export", json=body, headers=clerk).status_code == 403


def test_import_keeps_the_members_own_name(people):
    client, h, *_ = people
    wb = Workbook()
    wb.active.append(["Member Number", "Name", "Mobile", "Date Joined", "Last Membership Date", "Proposed By", "Name", "Seconded By", "Name", "Blood Group", "Date of Birth"])
    wb.active.append(["900", "Real Member", "39000001", "2020-01-01", "2026-11-30", "22", "Proposer", "33", "Seconder", "O +ve", "05/06/1980"])
    f = BytesIO()
    wb.save(f)
    client.post("/admin/import-members", files={"file": ("a.xlsx", f.getvalue())}, headers=h)
    d = client.get("/members/900/details", headers=h).json()
    assert (d["name"], d["proposed_by"], d["seconded_by"], d["blood_group"], d["date_of_birth"]) == ("Real Member", "Proposer (22)", "Seconder (33)", "O+", "1980-06-05")
