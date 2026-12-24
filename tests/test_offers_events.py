import base64
from datetime import timedelta

import pytest
from sqlalchemy import select

from app import api_offers, models as m
from app.api_lists import seed_lists
from app.api_members import today
from app.api_me import SESSION_SECONDS, _hash
from app.services import add_subscription
from helpers import headers, user

JPEG = base64.b64encode(b"\xff\xd8\xff sample").decode()


@pytest.fixture
def site(env):
    client, Session = env
    for name, role in (("boss", "admin"), ("sec", "office_secretary"), ("clerk", "office_staff")):
        user(Session, name, role)
    api_offers._wrong.clear()
    with Session() as s:
        seed_lists(s)
        for n, days in (("1", 30), ("2", -60)):
            x = m.Member(member_number=n, name=f"Member {n}")
            s.add(x)
            s.flush()
            add_subscription(s, x, "membership", today() + timedelta(days=days), "t")
        s.add(m.FamilyMember(member_id=1, relation="spouse", name="Wife", code="F1"))
        s.commit()
    h = {n: headers(client, n) for n in ("boss", "sec", "clerk")}

    def card(member_id=1, family_id=None):
        import time
        body = f"{member_id}.{int(time.time()) + SESSION_SECONDS}"
        return client.get("/member-app/card", params={"family_id": family_id} if family_id else {}, headers={"Authorization": f"Bearer {body}.{_hash(body)}"}).json()
    return client, Session, h, card


def offer(client, h, **more):
    p = client.post("/parties", json={"kind": "company", "name": more.pop("sponsor", "Cafe")}, headers=h["sec"]).json()["id"]
    body = {"party_id": p, "kind": "discount", "title": "10% off", "start_date": str(today()), "end_date": str(today()), "claim": "scan", "open_to": "family", **more}
    r = client.post("/offers", json=body, headers=h["sec"])
    key = client.post(f"/parties/{p}/provider-link", headers=h["sec"]).json()["url"].split("#")[1]
    return r, p, key


def test_provider_checks_and_limits(site):
    client, Session, h, card = site
    r, p, key = offer(client, h, limit_count=1, limit_every="month", total_limit=2)
    oid = r.json()["id"]
    check = lambda code, k=key: client.post("/public/provider/check", json={"key": k, "code": code}).json()
    use = lambda code, k=key: client.post("/public/provider/use", json={"key": k, "code": code, "offer_id": oid})
    c = card()
    assert c["valid"] and len(c["code"]) == 6 and c["offers"][0]["title"] == "10% off"
    assert use(c["code"]).status_code == 409  # must be checked first
    x = check(c["code"])
    assert x["valid"] and x["offers"][0]["can_use"] and "Member" not in str(x) and "name" not in x  # nothing about the person
    assert use(c["code"]).status_code == 200 and use(c["code"]).status_code == 409  # once a month
    assert card()["offers"][0]["can_use"] is False
    w = card(family_id=1)
    assert check(w["code"])["offers"][0]["can_use"] and use(w["code"]).status_code == 200  # each person has a limit of their own
    assert client.get("/offers", headers=h["clerk"]).json()[0]["used"] == 2
    _, _, other = offer(client, h, sponsor="Other shop")
    assert check(w["code"], other)["valid"] is False  # a number checked at one shop does not work at another
    late = card(2)
    assert late["valid"] is False and late["code"] is None and late["offers"] == []


def test_old_and_guessed_numbers_do_not_work(site):
    client, Session, h, card = site
    _, _, key = offer(client, h)
    code = card()["code"]
    with Session() as s:
        s.get(m.PrivilegeCode, code).expires = 0
        s.commit()
    post = lambda c: client.post("/public/provider/check", json={"key": key, "code": c})
    assert post(code).json()["valid"] is False
    codes = [post("111111").status_code for _ in range(20)]
    assert codes[-1] == 429
    assert client.post("/public/provider/check", json={"key": "wrong", "code": "1"}).status_code == 404


def test_offer_rules(site):
    client, Session, h, card = site
    assert offer(client, h, claim="show", limit_count=1)[0].status_code == 422
    r, p, key = offer(client, h, sponsor="Bakery", open_to="badminton", kind="free")
    assert card()["offers"] == []  # not a badminton player
    assert client.put(f"/offers/{r.json()['id']}/poster", json={"image": JPEG}, headers=h["sec"]).status_code == 200
    assert client.get(f"/public/pictures/offer/{r.json()['id']}").headers["content-type"] == "image/jpeg"
    assert client.post("/offers", json={}, headers=h["clerk"]).status_code == 403
    new = client.post(f"/parties/{p}/provider-link?new=true", headers=h["sec"]).json()["url"].split("#")[1]
    assert new != key and client.post("/public/provider", json={"key": key}).status_code == 404


def test_event_booking_overlap_and_cancel(site):
    client, Session, h, card = site
    b, day = h["sec"], str(today() + timedelta(days=5))
    add = lambda **k: client.post("/events", json={"name": "Programme", "day": day, "venue": "DJ Hall", "starts": "18:00", "ends": "21:00", **k}, headers=b)
    first = add(public=True).json()["id"]
    assert add(venue="Baburajan Hall", starts="20:00", ends="22:00").status_code == 409
    assert add(starts="21:00", ends="22:00").status_code == 201  # starts when the other ends
    assert add(starts="22:00", ends="21:00").status_code == 422 and add(starts="25:00").status_code == 422
    client.put("/settings/general", json={"event_all_venues": "0"}, headers=h["boss"])
    assert add(venue="Baburajan Hall", starts="20:00", ends="20:30").status_code == 201
    assert add(venue="dj hall", starts="20:00", ends="20:30").status_code == 409
    ics = client.get(f"/public/events/{first}/calendar.ics").text
    assert "DTSTART:" in ics and "T150000Z" in ics and "LOCATION:DJ Hall" in ics
    assert client.put(f"/events/{first}/brochure", json={"image": JPEG}, headers=b).status_code == 200
    client.post(f"/events/{first}/registrations", json={"name": "Guest", "mobile": "97300000000", "persons": 1}, headers=b)
    pid = client.get(f"/events/{first}", headers=b).json()["passes"][0]["id"]
    client.post(f"/passes/{pid}/issue", headers=b)
    code = client.get(f"/events/{first}", headers=b).json()["passes"][0]["code"]
    assert client.get(f"/public/pass/{code}/info").json()["event"] == "Programme"
    assert "viewBox" in client.get(f"/public/pass/{code}").text  # without it a phone shows only a part of the QR
    client.post(f"/events/{first}/cancel", headers=b)
    assert client.get(f"/public/events/{first}/calendar.ics").status_code == 404
    assert client.post("/access/check", json={"code": code}, headers=b).json()["reason"] == "Event cancelled"
    assert add().status_code == 201  # the hall is free again
    assert client.get("/events", headers=b).json()[0]["counts"]["issued"] in (0, 1)


def test_member_page_shows_events_bills_and_people(site):
    client, Session, h, card = site
    import time
    client.post("/events", json={"name": "Onam", "venue": "DJ Hall", "starts": "10:00", "ends": "11:00", "day": str(today()), "public": True}, headers=h["sec"])
    client.post("/events", json={"name": "Private", "venue": "DJ Hall", "starts": "12:00", "ends": "13:00", "day": str(today())}, headers=h["sec"])
    client.post("/bills", json={"member_number": "1", "invoice_type": "Member contribution", "due_date": str(today()), "lines": [{"text": "Flood relief", "rate": "5", "vat_percent": 0}]}, headers=h["sec"])
    body = f"1.{int(time.time()) + SESSION_SECONDS}"
    me = client.get("/member-app/me", headers={"Authorization": f"Bearer {body}.{_hash(body)}"}).json()
    assert [e["name"] for e in me["events"]] == ["Onam"] and me["bills"][0]["balance"] == "5.000" and [p["name"] for p in me["people"]] == ["Member 1", "Wife"]
    assert client.get("/member-app/card?family_id=99", headers={"Authorization": f"Bearer {body}.{_hash(body)}"}).status_code == 404
