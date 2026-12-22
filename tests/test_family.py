from helpers import headers, user


def test_family_cards(env):
    client, Session = env
    user(Session, "boss", "admin")
    from app.api_members import today
    from app.services import seed_defaults
    with Session() as s:
        seed_defaults(s)
        s.commit()
    h = headers(client, "boss")
    n = client.post("/members", json={"name": "A", "cpr": "000000001", "email": "a@b.c", "mobile": "1", "whatsapp": "1",
                                      "date_joined": str(today().replace(day=1))}, headers=h).json()["member_number"]
    url = f"/members/{n}/family"
    child = {"relation": "child", "name": "Child", "date_of_birth": f"{today().year - 10}-01-01"}
    assert client.post(url, json=child, headers=h).status_code == 201
    old = {**child, "name": "Elder", "date_of_birth": f"{today().year - 20}-01-01"}
    assert client.post(url, json=old, headers=h).status_code == 422
    assert client.post(url, json={**old, "exception_reason": "approved"}, headers=h).status_code == 201
    link = client.get(f"/members/{n}/cards-link", headers=h).json()["url"].split("#")[1]
    cards = client.get(f"/public/cards?{link}").json()
    assert [c["relation"] for c in cards] == ["Member", "Child", "Child"]
    assert client.get("/public/cards?c=x&t=y").status_code == 404
