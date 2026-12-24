from helpers import headers, user


def test_events_and_access(env):
    client, Session = env
    user(Session, "boss", "admin")
    from app.api_members import today
    from app.services import seed_defaults
    with Session() as s:
        seed_defaults(s)
        s.commit()
    h = headers(client, "boss")
    n = client.post("/members", json={"name": "A", "cpr": "000000001", "email": "a@b.c", "mobile": "1", "whatsapp": "1"},
                    headers=h).json()["member_number"]
    assert client.get(f"/members/{n}/card.svg", headers=h).status_code == 200
    assert client.put("/access/grace", json={"days": 5}, headers=h).status_code == 200
    body = {"member_number": n, "allow": True, "until": str(today()), "reason": "test"}
    assert client.post("/access/override", json=body, headers=h).status_code == 200
    e = client.post("/events", json={"name": "Onam", "venue": "DJ Hall", "starts": "00:00", "ends": "23:59", "day": str(today()), "pass_limit": 1, "approve_all": True}, headers=h).json()["id"]
    reg = {"name": "Guest", "mobile": "97300000000", "persons": 2}
    assert client.post(f"/events/{e}/registrations", json=reg, headers=h).status_code == 201
    assert client.post(f"/events/{e}/issue-all", headers=h).json()["issued"] == 1
    code = client.get(f"/events/{e}", headers=h).json()["passes"][0]["code"]
    first = client.post("/access/check", json={"code": code}, headers=h).json()
    again = client.post("/access/check", json={"code": code}, headers=h).json()
    assert first["allowed"] and not again["allowed"]
    assert client.get(f"/public/pass/{code}").status_code == 200
    assert len(client.get("/access/log", headers=h).json()) == 2
    assert client.post("/admin/clear-test-data", json={"confirm": "DELETE TEST DATA"}, headers=h).status_code == 200
