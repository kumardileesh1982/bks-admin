import smtplib
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from app import mailer, messaging as g, models as m
from app.api_lists import seed_lists
from app.api_members import today
from app.reports import dues
from app.services import outstanding
from helpers import headers, user
from test_office import person


@pytest.fixture
def office(env, monkeypatch):
    client, Session = env
    for name, role in (("boss", "admin"), ("clerk", "office_staff"), ("tre", "treasurer"), ("sec", "general_secretary"), ("pres", "president"), ("osec", "office_secretary")):
        user(Session, name, role)
    monkeypatch.delenv("SMTP_USER", raising=False)
    with Session() as s:
        seed_lists(s)
        s.commit()
    return client, Session, lambda n: headers(client, n)


@pytest.fixture
def post(monkeypatch):
    """A mail account that only keeps what was sent."""
    out = []

    class Fake:
        bad, broken = set(), False

        def __enter__(self):
            if Fake.broken:
                raise smtplib.SMTPAuthenticationError(535, b"no")
            return self

        def __exit__(self, *_):
            pass

        def send(self, to, subject, text):
            if to in Fake.bad:
                raise smtplib.SMTPRecipientsRefused({to: (550, b"no")})
            out.append((to, subject, text))

    monkeypatch.setattr(mailer, "Post", Fake)
    monkeypatch.setattr(mailer, "ready", lambda: True)
    monkeypatch.setattr("app.api_messages.send_now", lambda: None)  # the worker is called by hand here
    return out, Fake


def test_reminders_keep_the_daily_limit_and_skip_who_paid(office, post):
    client, Session, h = office
    out, Fake = post
    for i in range(7):
        person(Session, str(100 + i), 2, email=f"m{i}@example.com" if i else None)
    person(Session, "200", 2, email="held@example.com", status="on_hold")
    r = client.get("/messages", headers=h("tre")).json()
    assert (r["ready"], r["no_email_count"]) == (6, 1)
    assert client.put("/messages/settings", json={"msg_email_limit": 3}, headers=h("tre")).status_code == 403
    assert client.put("/messages/settings", json={"msg_email_limit": 3}, headers=h("boss")).status_code == 200
    assert [p["count"] for p in client.get("/messages", headers=h("tre")).json()["plan"]] == [3, 3]
    assert client.post("/messages/reminders", json={"months": 1}, headers=h("clerk")).status_code == 403
    assert client.post("/messages/reminders", json={"months": 1}, headers=h("tre")).json() == {"queued": 6}
    assert client.post("/messages/reminders", json={"months": 1}, headers=h("tre")).json() == {"queued": 0}  # nobody twice
    Fake.bad = {"m2@example.com"}
    day = today()
    with Session() as s:
        assert g.send_waiting(s, day) == 2
        assert g.send_waiting(s, day) == 1 and g.send_waiting(s, day) == 0  # the limit of the day
    total = dues_of(Session, "101")
    assert out[0][0] == "m1@example.com" and f"BD {total:.3f}" in out[0][2] and "[" not in out[0][2]
    client.post("/members/105/payments", json={"months": 3, "codes": ["membership"], "method": "cash"}, headers=h("clerk"))
    client.post("/messages/reminders/pause", headers=h("tre"))
    with Session() as s:
        assert g.send_waiting(s, day + timedelta(days=1)) == 0
    client.post("/messages/reminders/continue", headers=h("tre"))
    with Session() as s:
        assert g.send_waiting(s, day + timedelta(days=1)) == 1
        assert sorted(s.scalars(select(m.Message.status))) == ["failed", "sent", "sent", "sent", "sent", "skipped"]
    assert len({x[0] for x in out}) == 4


def dues_of(Session, number):
    with Session() as s:
        return outstanding(s, s.scalar(select(m.Member).where(m.Member.member_number == number)), today())["total"]


def test_a_mail_problem_stops_and_waits(office, post):
    client, Session, h = office
    out, Fake = post
    person(Session, "100", 2, email="a@example.com")
    client.post("/messages/reminders", json={}, headers=h("tre"))
    Fake.broken = True
    with Session() as s:
        assert g.send_waiting(s, today()) == 0
    assert "refused the login" in client.get("/messages", headers=h("tre")).json()["error"]
    Fake.broken = False
    with Session() as s:
        assert g.send_waiting(s, today()) == 0  # not again before 15 minutes
    client.post("/messages/reminders", json={}, headers=h("tre"))
    with Session() as s:
        assert g.send_waiting(s, today()) == 1
    assert client.get("/messages", headers=h("tre")).json()["error"] is None


def test_automatic_reminders_run_once_a_month(office, post):
    client, Session, h = office
    person(Session, "100", 2, email="a@example.com")
    client.put("/messages/settings", json={"msg_auto": 1, "msg_auto_day": 5}, headers=h("boss"))
    count = lambda: len(client.get("/messages/log", headers=h("tre")).json())
    now = datetime(today().year, today().month, 5, 10)
    for when, want in ((now.replace(day=4), 0), (now.replace(hour=8), 0), (now, 1), (now.replace(day=20), 1)):
        with Session() as s:
            g.automatic(s, when)
        assert count() == want


def test_one_message_for_a_receipt(office, post):
    client, Session, h = office
    person(Session, "100", 2, email="a@example.com")
    client.put("/messages/settings", json={"msg_whatsapp_limit": 1}, headers=h("boss"))
    r = client.post("/members/100/payments", json={"months": 1, "codes": ["membership"], "method": "cash"}, headers=h("clerk")).json()
    assert r["emailed"] is None
    url = f"/receipts/{r['receipt_no']}/send"
    x = client.post(url, json={"channel": "whatsapp"}, headers=h("clerk")).json()["open"]
    assert x.startswith("https://wa.me/97339000000?text=") and r["receipt_no"] in x
    assert "limit" in client.post(url, json={"channel": "whatsapp"}, headers=h("clerk")).json()["detail"]
    assert client.post(url, json={"channel": "sms"}, headers=h("clerk")).status_code == 409
    assert client.post(url, json={"channel": "email", "to": "b@example.com"}, headers=h("clerk")).json() == {"sent": "b@example.com"}
    assert client.post(url, json={"channel": "email", "to": "x@example.com, y@example.com"}, headers=h("clerk")).status_code == 422
    client.put("/messages/settings", json={"msg_receipt_auto": 1}, headers=h("boss"))
    assert client.post("/members/100/payments", json={"months": 1, "codes": ["membership"], "method": "card"}, headers=h("clerk")).json()["emailed"] == "a@example.com"


def test_waive_only_one_charge(office):
    client, Session, h = office
    person(Session, "100", 2)
    w = client.get("/members/100/waivable", headers=h("clerk")).json()["subscriptions"][0]["periods"]
    names = {c["name"]: Decimal(c["amount"]) for c in w[0]["charges"]}
    one = next(n for n in names if "elfare" in n)
    ids, before = [p["id"] for p in w[:2]], dues_of(Session, "100")
    ask = lambda charges: client.post("/members/100/waivers", json={"kind": "charges", "period_ids": ids, "charges": charges, "reason": "committee", "committee_ref": "item 6"}, headers=h("clerk"))
    assert ask([]).status_code == 422 or ask([]).status_code == 409
    assert "Waive months" in ask(list(names)).json()["detail"]
    r = ask([one])
    assert r.status_code < 300, r.text
    row = client.get("/waivers", headers=h("tre")).json()[0]
    want = (names[one] * 2 * Decimal("1.1")).quantize(Decimal("0.001"))
    assert row["charges"] == [one] and Decimal(row["amount"]) == want
    assert dues_of(Session, "100") == before
    assert client.post(f"/waivers/{row['id']}/approve", json={"note": ""}, headers=h("tre")).status_code == 200
    assert dues_of(Session, "100") == before - want
    with Session() as s:
        assert sum(x["due"] for x in dues(s, today(), today())) == before - want
    r = client.post("/members/100/payments", json={"months": 1, "codes": ["membership"], "method": "cash"}, headers=h("clerk")).json()
    assert Decimal(r["amount"]) == (before / len(w) if len(w) == 0 else sum(names.values()) * Decimal("1.1") - want / 2)
    link = client.get(f"/receipts/{r['receipt_no']}/link", headers=h("clerk")).json()["url"]
    t = link.split("t=")[1]
    assert one not in str(client.get(f"/public/receipts/{r['receipt_no']}?t={t}").json()["items"])


def test_tally_file_balances(office):
    client, Session, h = office
    person(Session, "100", 3, badminton=True)
    a = client.post("/members/100/payments", json={"months": 2, "codes": ["membership", "badminton"], "method": "cash"}, headers=h("clerk")).json()
    client.post(f"/receipts/{a['receipt_no']}/reverse", json={"reason": "wrong"}, headers=h("tre"))
    client.post("/members/100/payments", json={"months": 1, "codes": ["membership"], "method": "bank"}, headers=h("clerk"))
    client.post("/receipts", json={"payer_name": "Shop & Sons", "about": "Hall <rent>", "amount": "110.000", "vat_percent": 10, "method": "cash", "bills": []}, headers=h("clerk"))
    desk = client.get("/desks", headers=h("clerk")).json()[0]
    client.post(f"/desks/{desk['id']}/payments", json={"service": desk["services"][0], "name": "Guest", "amount": "2.500", "method": "cash"}, headers=h("clerk"))
    q = f"?day_from={today()}&day_to={today()}"
    assert client.get("/tally/preview" + q, headers=h("clerk")).status_code == 403
    p = client.get("/tally/preview" + q, headers=h("tre")).json()
    assert p["count"] == 4 and p["missing"]  # the desk money waits for its settlement
    assert client.get("/tally/export" + q, headers=h("tre")).status_code == 409
    keys = client.get("/tally/ledgers", headers=h("tre")).json()["ledgers"]
    assert client.put("/tally/ledgers", json={k["key"]: "L " + k["label"][:150] for k in keys if not k["ledger"]}, headers=h("tre")).status_code == 200
    due = next(d for d in client.get("/desks", headers=h("tre")).json() if d["id"] == desk["id"])
    assert client.post(f"/desks/{desk['id']}/settle", json={"total": due["unsettled"]}, headers=h("tre")).status_code < 300
    xml = client.get("/tally/export" + q, headers=h("tre"))
    root = ET.fromstring(xml.content)
    rows = root.findall(".//VOUCHER")
    assert len(rows) == 5
    for v in rows:
        lines = [(x.findtext("LEDGERNAME"), x.findtext("ISDEEMEDPOSITIVE"), Decimal(x.findtext("AMOUNT"))) for x in v.findall("ALLLEDGERENTRIES.LIST")]
        assert sum(x[2] for x in lines) == 0 and all((yes == "Yes") == (n < 0) for _, yes, n in lines)
    kinds = {v.findtext("VOUCHERNUMBER"): v.findtext("VOUCHERTYPENAME") for v in rows}
    assert kinds[a["receipt_no"]] == "Receipt" and kinds[a["receipt_no"] + "-R"] == "Payment"
    assert client.get("/tally/export" + q + "&form=xlsx", headers=h("tre")).status_code == 200
    p = client.get("/tally/preview" + q, headers=h("tre")).json()
    assert sum(Decimal(t["debit"]) for t in p["totals"]) == sum(Decimal(t["credit"]) for t in p["totals"])


def test_hall_screen_shows_only_public_things(office):
    client, Session, h = office
    body = {"name": "Hall"}
    assert client.post("/displays", json=body, headers=h("clerk")).status_code == 403
    d = client.post("/displays", json=body, headers=h("osec")).json()
    key = d["url"].split("#")[1]
    day = str(today())
    client.post("/notices", json={"title": "Office closed", "body": "Friday", "start_date": day, "end_date": day}, headers=h("osec"))
    client.post("/notices", json={"title": "Old", "start_date": "2020-01-01", "end_date": "2020-01-02"}, headers=h("osec"))
    with Session() as s:
        s.add_all([m.Event(name="Open", day=today(), end_day=today(), public=True, pass_limit=1, approve_all=False, reentry=False), m.Event(name="Private", day=today(), end_day=today(), public=False, pass_limit=1, approve_all=False, reentry=False)])
        s.commit()
    r = client.get("/public/slides/" + key).json()
    assert [x["title"] for x in r["slides"]] == ["Open", "Office closed"]
    assert client.get("/displays", headers=h("osec")).json()[0]["online"]
    assert client.get("/public/slides/wrong").status_code == 404
    client.post(f"/displays/{d['id']}/remove", headers=h("osec"))
    assert client.get("/public/slides/" + key).status_code == 404


def test_review_only_for_the_committee(office):
    client, Session, h = office
    person(Session, "100", 2, cpr="800101234")
    assert client.get("/review/100", headers=h("clerk")).status_code == 403
    r = client.get("/review/100", headers=h("sec")).json()
    assert r["cpr"] is None and Decimal(r["total_due"]) == dues_of(Session, "100")
    assert client.get("/review/100?cpr=true", headers=h("sec")).json()["cpr"] == "800101234"


def test_padasala_link(office):
    client, Session, h = office
    person(Session, "100", 2, cpr="800101234")
    assert client.get("/link/padasala/parent?q=100").status_code == 401
    assert client.post("/padasala/key", headers=h("osec")).status_code == 403
    key = {"X-Link-Key": client.post("/padasala/key", headers=h("boss")).json()["key"]}
    assert client.get("/link/padasala/parent?q=100", headers={"X-Link-Key": "x"}).status_code == 401
    assert client.get("/link/padasala/parent?q=100", headers=key).json() == [{"member_number": "100", "name": "Sample", "active": True, "children": []}]
    assert client.get("/link/padasala/parent?q=39000000", headers=key).json()[0]["member_number"] == "100"
    assert client.get("/link/padasala/parent?q=Sam", headers=key).json() == [] == client.get("/link/padasala/parent?q=390000", headers=key).json()
    body = {"uid": "P-1", "name": "Parent", "amount": "5.000"}
    one = client.post("/link/padasala/collections", json=body, headers=key)
    assert one.status_code == 200, one.text
    assert client.post("/link/padasala/collections", json=body, headers=key).json() == {"receipt_no": one.json()["receipt_no"], "already": True}
    assert client.post("/link/padasala/collections", json={**body, "amount": "6"}, headers=key).status_code == 409
    assert client.get("/link/padasala/summary", headers=key).json()["unsettled"] == "5.000"
    client.post(f"/receipts/{one.json()['receipt_no']}/reverse", json={"reason": "wrong"}, headers=h("tre"))
    assert client.post("/link/padasala/collections", json=body, headers=key).json()["already"]
    client.post("/padasala/key", headers=h("boss"))
    assert client.get("/link/padasala/summary", headers=key).status_code == 401


def test_member_app(office):
    client, Session, h = office
    person(Session, "100", 2, email="a@example.com")
    code = client.post("/members/100/login-code", headers=h("boss")).json()["code"]
    me = {"Authorization": "Bearer " + client.post("/member-app/verify", json={"email": "a@example.com", "code": code}).json()["token"]}
    r = client.get("/member-app/me", headers=me).json()
    months = r["subscriptions"][0]["months"]
    assert sum(Decimal(x["balance"]) for x in months) == Decimal(r["total_due"]) == dues_of(Session, "100")
    for _ in range(3):
        assert client.post("/member-app/problem", json={"text": "I paid in May"}, headers=me).status_code == 201
    assert client.post("/member-app/problem", json={"text": "I paid in May"}, headers=me).status_code == 409
    p = client.get("/problems", headers=h("tre")).json()[0]
    assert p["shown"]["total"] == r["total_due"]
    client.post(f"/problems/{p['id']}", json={"answer": "Corrected"}, headers=h("tre"))
    assert client.get("/member-app/me", headers=me).json()["problems"][0]["answer"] == "Corrected"
    assert client.get("/app", follow_redirects=False).headers["location"] == "/static/me.html"
    for f in ("app.webmanifest", "sw.js", "icon-512.png", "slides.html", "screen.html"):
        assert client.get("/static/" + f).status_code == 200
