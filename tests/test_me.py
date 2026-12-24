from helpers import headers, user


def test_member_login(env, monkeypatch):
    client, Session = env
    user(Session, "boss", "admin")
    from app import api_me
    from app.services import seed_defaults
    with Session() as s:
        seed_defaults(s)
        s.commit()
    sent = []
    monkeypatch.setattr(api_me, "send_mail", lambda to, subject, text: sent.append(text.split("code is ")[1][:6]))
    h = headers(client, "boss")
    client.post("/members", json={"name": "A", "cpr": "000000001", "email": "A@b.com", "mobile": "1", "whatsapp": "1"}, headers=h)
    assert client.post("/member-app/request", json={"email": "no@b.com"}).status_code == 200 and not sent
    client.post("/member-app/request", json={"email": "a@b.com"})
    wrong = "000000" if sent[0] != "000000" else "111111"
    assert client.post("/member-app/verify", json={"email": "a@b.com", "code": wrong}).status_code == 401
    ok = {"email": "a@b.com", "code": sent[0]}
    token = client.post("/member-app/verify", json=ok).json()["token"]
    assert client.post("/member-app/verify", json=ok).status_code == 401
    auth = {"Authorization": f"Bearer {token}"}
    assert client.get("/member-app/me", headers=auth).json()["name"] == "A"
    assert client.get("/members/search?q=A", headers=auth).status_code == 401
    assert client.get("/member-app/me", headers=h).status_code == 401
