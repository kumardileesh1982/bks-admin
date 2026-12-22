from datetime import date

from app import models as m
from app.services import add_subscription

from helpers import PW, headers, login, user


def test_login_works_and_wrong_password_fails(env):
    client, Session = env
    user(Session, "asha", "accounts")
    assert login(client, "asha").status_code == 200
    assert login(client, "asha", "wrong").status_code == 401
    assert login(client, "nobody").status_code == 401
    assert client.get("/auth/me").status_code == 401


def test_account_locks_after_five_wrong_attempts(env):
    client, Session = env
    user(Session, "asha", "accounts")
    for _ in range(5):
        assert login(client, "asha", "wrong").status_code == 401
    assert login(client, "asha").status_code == 429


def test_new_user_must_change_password_first(env):
    client, Session = env
    user(Session, "asha", "accounts", must_change=True)
    h = headers(client, "asha")
    assert client.get("/members/1/dues", headers=h).status_code == 403
    r = client.post("/auth/change-password", headers=h, json={"old_password": PW, "new_password": "a-new-long-password"})
    assert r.status_code == 200
    assert login(client, "asha", "a-new-long-password").status_code == 200
    assert client.get("/members/1/dues", headers=h).status_code == 404  # allowed now, member does not exist


def test_roles_limit_what_people_can_do(env):
    client, Session = env
    user(Session, "lib", "library")
    user(Session, "acc", "accounts")
    with Session() as s:
        mem = m.Member(member_number="10001", name="Sample")
        s.add(mem)
        s.flush()
        add_subscription(s, mem, "membership", date(2026, 9, 30), "test")
        s.commit()
    url = "/members/10001/dues?as_of=2026-12-20"
    assert client.get(url, headers=headers(client, "lib")).status_code == 403
    r = client.get(url, headers=headers(client, "acc"))
    assert r.status_code == 200 and r.json()["total"] == "5.500"
    assert r.json()["paid_up_to"]["membership"] == "2026-09-30"
    assert client.get(url).status_code == 401


def test_only_admin_manages_users_and_can_switch_them_off(env):
    client, Session = env
    user(Session, "boss", "admin")
    user(Session, "acc", "accounts")
    assert client.get("/users", headers=headers(client, "acc")).status_code == 403
    h = headers(client, "boss")
    body = {"username": "Newbie", "full_name": "New Person", "role": "library", "temp_password": "temporary-pass-1"}
    assert client.post("/users", headers=h, json=body).status_code == 201
    assert client.post("/users", headers=h, json=body).status_code == 409
    assert client.post("/users", headers=h, json={**body, "username": "x1y2", "role": "wizard"}).status_code == 422
    uid = next(u["id"] for u in client.get("/users", headers=h).json() if u["username"] == "newbie")
    assert client.patch(f"/users/{uid}", headers=h, json={"active": False}).status_code == 200
    assert login(client, "newbie", "temporary-pass-1").status_code == 401
    boss_id = next(u["id"] for u in client.get("/users", headers=h).json() if u["username"] == "boss")
    assert client.patch(f"/users/{boss_id}", headers=h, json={"active": False}).status_code == 422


def test_switched_off_user_loses_access_at_once(env):
    client, Session = env
    user(Session, "boss", "admin")
    user(Session, "acc", "accounts")
    h_acc = headers(client, "acc")
    assert client.get("/auth/me", headers=h_acc).status_code == 200
    h_boss = headers(client, "boss")
    uid = next(u["id"] for u in client.get("/users", headers=h_boss).json() if u["username"] == "acc")
    client.patch(f"/users/{uid}", headers=h_boss, json={"active": False})
    assert client.get("/auth/me", headers=h_acc).status_code == 401
