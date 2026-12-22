from app import models as m
from app.security import hash_password

PW = "correct-horse-1"


def user(Session, name, role, must_change=False):
    with Session() as s:
        s.add(m.User(username=name, full_name=name.title(), role=role, password_hash=hash_password(PW),
                     must_change_password=must_change))
        s.commit()


def login(client, name, pw=PW):
    return client.post("/auth/login", json={"username": name, "password": pw})


def headers(client, name):
    return {"Authorization": "Bearer " + login(client, name).json()["access_token"]}
