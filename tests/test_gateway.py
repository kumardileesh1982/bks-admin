"""The whole path: website rules -> gateway PC -> (fake) Hikvision devices -> entry log."""
import configparser
import sys
from datetime import date, datetime, timedelta
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest
from sqlalchemy import select

from app import models as m
from app.api_members import today
from fake_hikvision import Fake
from helpers import headers, user

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app" / "gateway"))
import bks_gateway  # noqa: E402


def add_member(client, h, name, cpr, paid=True, **more):
    body = {"name": name, "cpr": cpr, "email": f"{cpr}@example.com", "mobile": "39000000", "whatsapp": "39000000",
            "date_joined": str(today() + timedelta(days=20) if paid else today() - timedelta(days=40)), **more}
    n = client.post("/members", json=body, headers=h).json()["member_number"]
    client.get(f"/members/{n}", headers=h)
    return n


@pytest.fixture
def site(env, tmp_path):
    client, Session = env
    user(Session, "boss", "admin")
    h = headers(client, "boss")
    door, cam = Fake(), Fake()
    ids = [client.post("/access/devices", json={"name": "Main door", "kind": "door", "host": door.host}, headers=h).json()["id"],
           client.post("/access/devices", json={"name": "Car gate", "kind": "anpr", "host": cam.host}, headers=h).json()["id"]]
    z = ZipFile(BytesIO(client.post("/access/gateway.zip", headers=h).content))
    config = configparser.ConfigParser(interpolation=None)
    config.read_string(z.read("bks-gateway/config.ini").decode().replace("password = ", "password = secret-1"))
    assert "bks-gateway/start_gateway.bat" in z.namelist()

    class Local(bks_gateway.Gateway):
        def server(self, method, path, body=None):
            r = client.request(method, path, json=body, headers={"X-Gateway-Key": self.key})
            r.raise_for_status()
            return r.json()

    def restart():
        return Local(config, tmp_path)
    return client, Session, h, door, cam, ids, restart


def now(offset=0):
    return (datetime.now(bks_gateway.BAHRAIN) + timedelta(seconds=offset)).isoformat(timespec="seconds")


def test_doors_hold_only_people_who_may_enter(site):
    client, Session, h, door, cam, ids, restart = site
    ok = add_member(client, h, "Paid", "000000001")
    late = add_member(client, h, "Late", "000000002", paid=False)
    client.post(f"/members/{ok}/family", json={"relation": "spouse", "in_bahrain": False, "working": False, "interests": "Sports", "name": "Wife"}, headers=h)
    r = client.post("/access/cards/prepare", headers=h).json()
    assert r["made"] == 2
    g = restart()
    g.once()
    assert sorted(p["name"] for p in door.people.values()) == ["Paid", "Wife"]
    # the device itself stops the card on the last paid day, even with no internet
    end = next(p for p in door.people.values() if p["name"] == "Paid")["Valid"]["endTime"]
    assert end == f"{today() + timedelta(days=19)}T23:59:59"
    n = len(door.calls)
    restart().once()  # after a restart nothing unchanged is sent again
    assert all("SetUp" not in c[1] for c in door.calls[n:])
    # hold: member and spouse are taken off the door
    client.post(f"/members/{ok}/status", json={"status": "on_hold", "reason": "abroad"}, headers=h)
    restart().once()
    assert not door.people and not door.cards
    # manual allow for the late member
    client.post("/access/override", json={"member_number": late, "allow": True, "until": str(today()), "reason": "committee"}, headers=h)
    restart().once()
    assert [p["name"] for p in door.people.values()] == ["Late"]
    # a replaced card removes the old number
    old = next(iter(door.cards))
    client.post("/access/cards/replace", json={"member_number": late}, headers=h)
    restart().once()
    assert old not in door.cards and len(door.cards) == 1
    assert client.get("/access", headers=h).json()["devices"][0]["online"]


def test_entry_log_from_the_door_is_saved_once(site):
    client, Session, h, door, cam, ids, restart = site
    add_member(client, h, "Paid", "000000001")
    client.post("/access/cards/prepare", headers=h)
    g = restart()
    g.once()
    person = next(iter(door.people))
    door.events += [{"minor": 1, "time": now(1), "doorNo": 1, "serialNo": i, "employeeNoString": person} for i in range(1, 13)]
    door.events += [{"minor": 21, "time": now(2), "doorNo": 1, "serialNo": 13}, {"minor": 9, "time": now(2), "doorNo": 1, "serialNo": 14, "cardNo": "55551234"}]
    g.once()
    g.once()
    restart().once()
    log = client.get("/access/log", headers=h).json()
    assert len(log) == 13
    assert sum(x["allowed"] for x in log) == 12 and log[-1]["device"] == "Main door"
    assert any(x["who"] == "Unknown card ending 1234" and not x["allowed"] for x in log)


def test_entries_wait_while_the_website_is_down(site):
    client, Session, h, door, cam, ids, restart = site
    add_member(client, h, "Paid", "000000001", vehicles="123 456")
    g = restart()
    g.once()
    cam.plates.append((now(1).replace("-", "").replace(":", ""), now(1), "123456"))
    g.plate_work(g.groups()[1])  # no website needed
    g.save()
    assert cam.opened == ["/ISAPI/Parking/channels/1/barrierGate"]
    restart().once()
    log = client.get("/access/log", headers=h).json()
    assert [(x["plate"], x["allowed"]) for x in log] == [("123456", True)]


def test_barrier_stays_closed_for_unknown_and_unpaid_plates(site):
    client, Session, h, door, cam, ids, restart = site
    add_member(client, h, "Late", "000000002", paid=False, vehicles="777")
    g = restart()
    g.once()
    stamp = lambda s: now(s).replace("-", "").replace(":", "")
    cam.plates += [(stamp(1), now(1), "777"), (stamp(2), now(2), "999"), (stamp(3), now(-600), "777")]
    g.once()
    assert cam.opened == []
    assert {x["plate"] for x in client.get("/access/log", headers=h).json()} == {"777", "999"}


def test_open_now_and_device_problems(site):
    client, Session, h, door, cam, ids, restart = site
    c = client.post(f"/access/devices/{ids[0]}/open", json={"reason": "Visitor"}, headers=h).json()["id"]
    g = restart()
    g.once()
    assert door.opened == ["/ISAPI/AccessControl/RemoteControl/door/1"]
    assert client.get(f"/access/commands/{c}", headers=h).json()["result"] == "Opened"
    with Session() as s:  # an old request is never carried out late
        s.add(m.GateCommand(device_id=ids[0], who="boss", reason="old", created=1000))
        s.commit()
    g.once()
    assert len(door.opened) == 1
    door.fail = True
    g.once()
    d = client.get("/access", headers=h).json()["devices"]
    assert not d[0]["online"] and "500" in d[0]["error"] and d[1]["online"]


def test_wrong_device_password_is_not_tried_again_and_again(site):
    client, Session, h, door, cam, ids, restart = site
    g = restart()
    g.config[f"device {ids[0]}"]["password"] = "wrong"
    g.once()
    assert "password" in client.get("/access", headers=h).json()["devices"][0]["error"]
    assert g.wait_until[door.host] > 0
    g.once()
    assert door.refused == 1  # a few wrong tries would lock a real device


def test_event_passes_go_to_the_door_for_their_day(site):
    client, Session, h, door, cam, ids, restart = site
    e = client.post("/events", json={"name": "Onam", "venue": "DJ Hall", "starts": "00:00", "ends": "23:59", "day": str(today()), "pass_limit": 5, "approve_all": True}, headers=h).json()["id"]
    client.post(f"/events/{e}/registrations", json={"name": "Guest", "mobile": "97300000000", "persons": 2}, headers=h)
    client.post(f"/events/{e}/issue-all", headers=h)
    g = restart()
    g.once()
    p = next(iter(door.people.values()))
    assert (p["name"], p["maxOpenDoorTime"], p["Valid"]["beginTime"]) == ("Guest", 2, f"{today()}T00:00:00")


def test_gateway_needs_its_key(site):
    client, Session, h, *_ = site
    assert client.get("/gateway/plan").status_code == 401
    assert client.get("/gateway/plan", headers={"X-Gateway-Key": "x"}).status_code == 401
    assert client.get("/gateway/plan", headers=h).status_code == 401
