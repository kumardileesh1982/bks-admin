from helpers import headers, user


def test_add_edit_and_permissions(env):
    client, Session = env
    user(Session, "clerk", "membership")
    user(Session, "pres", "president")
    from app.services import seed_defaults
    with Session() as s:
        seed_defaults(s)
        s.commit()
    h = headers(client, "clerk")
    new = {"name": "Sample", "cpr": "000000001", "email": "a@example.com", "mobile": "1", "whatsapp": "1"}
    assert client.post("/members", json={"name": "Only"}, headers=h).status_code == 422
    n = client.post("/members", json=new, headers=h).json()["member_number"]
    assert client.post("/members", json=new, headers=h).status_code == 409
    url = f"/members/{n}/details"
    assert client.put(url, json={"spouse": "S", "blood_group": "O+"}, headers=h).json()["changed"] == ["blood_group", "spouse"]
    d = client.get(url, headers=h).json()
    assert d["spouse"] == "S" and d["name"] == "Sample"
    p = headers(client, "pres")
    assert client.get(url, headers=p).json()["cpr"] == "•••001"
    assert client.put(url, json={"spouse": "X"}, headers=p).status_code == 403
