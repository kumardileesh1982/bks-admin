"""BKS gateway: links the BKS website to the Hikvision doors and number plate cameras.

Runs on one PC at BKS that is always on. It needs only Python 3.10 or newer, nothing else to install.
It calls the website; nothing on the internet can call the PC. If the internet is down, the doors keep
working from the list they already hold, and cameras keep working from the last list on this PC.
"""
import configparser
import json
import logging
import logging.handlers
import re
import sys
import threading
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
BAHRAIN = timezone(timedelta(hours=3))
PLAN_SECONDS, COMMAND_SECONDS, DOOR_LOG_SECONDS, PLATE_SECONDS = 120, 3, 10, 1
PASSED = {1, 2, 38, 75}  # Hikvision event numbers for "entry allowed": card or QR, card with PIN, fingerprint, face
WRONG_PASSWORD_WAIT = 35 * 60  # Hikvision locks the login after a few wrong tries; wait instead of making it worse
log = logging.getLogger("bks")


class DeviceError(Exception):
    pass


class WrongPassword(DeviceError):
    pass


class OneTry(urllib.request.HTTPDigestAuthHandler):
    """Python repeats a refused login several times, which would lock the device. This tries once."""

    def http_error_401(self, req, fp, code, msg, hdrs):
        if req.has_header("Authorization"):
            return None
        return super().http_error_401(req, fp, code, msg, hdrs)


class Hikvision:
    """The few ISAPI calls that are needed, with the device's own (digest) login."""

    def __init__(self, host: str, username: str, password: str):
        self.base = f"http://{host}"
        store = urllib.request.HTTPPasswordMgrWithDefaultRealm()
        store.add_password(None, self.base, username, password)
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), OneTry(store))

    def call(self, method: str, path: str, body=None) -> bytes:
        if isinstance(body, dict):
            data, kind = json.dumps(body).encode(), "application/json"
        else:
            data, kind = (body.encode() if body else None), "application/xml"
        req = urllib.request.Request(self.base + path, data=data, method=method, headers={"Content-Type": kind})
        try:
            with self.opener.open(req, timeout=10) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 401:
                raise WrongPassword("The device refused the username or password in config.ini")
            detail = re.sub(r"\s+", " ", e.read(300).decode("utf-8", "replace"))
            raise DeviceError(f"The device answered {e.code} for {path.split('?')[0]}: {detail}"[:290])
        except ValueError:  # Python's message when the login is refused twice
            raise WrongPassword("The device refused the username or password in config.ini")
        except OSError as e:
            raise DeviceError(f"Cannot reach the device: {getattr(e, 'reason', e)}"[:290])

    def save_person(self, p: dict, doors: list[int]):
        numbers = ",".join(map(str, doors))
        self.call("PUT", "/ISAPI/AccessControl/UserInfo/SetUp?format=json", {"UserInfo": {
            "employeeNo": p["id"], "name": p["name"], "userType": "normal", "doorRight": numbers,
            "RightPlan": [{"doorNo": d, "planTemplateNo": "1"} for d in doors], "maxOpenDoorTime": p["times"],
            "Valid": {"enable": True, "beginTime": p["begin"] + "T00:00:00", "endTime": min(p["end"], "2037-12-31") + "T23:59:59", "timeType": "local"}}})
        for number in filter(None, (p["card"], p.get("chip"))):  # the QR, and the chip when the card has one
            self.call("PUT", "/ISAPI/AccessControl/CardInfo/SetUp?format=json",
                      {"CardInfo": {"employeeNo": p["id"], "cardNo": number, "cardType": "normalCard"}})

    def delete_person(self, person_id: str):
        self.call("PUT", "/ISAPI/AccessControl/UserInfo/Delete?format=json",
                  {"UserInfoDelCond": {"EmployeeNoList": [{"employeeNo": person_id}]}})

    def door_events(self, since: str, until: str) -> list[dict]:
        found, position = [], 0
        while True:
            answer = json.loads(self.call("POST", "/ISAPI/AccessControl/AcsEvent?format=json", {"AcsEventCond": {
                "searchID": str(int(time.time())), "searchResultPosition": position, "maxResults": 10, "major": 5, "minor": 0,
                "startTime": since, "endTime": until}}))["AcsEvent"]
            rows = answer.get("InfoList") or []
            found += rows
            position += len(rows)
            if answer.get("responseStatusStrg") != "MORE" or not rows or position >= 2000:
                return found

    def open_door(self, door: int):
        self.call("PUT", f"/ISAPI/AccessControl/RemoteControl/door/{door}", "<RemoteControlDoor><cmd>open</cmd></RemoteControlDoor>")

    def plates(self, channel: int, after: str) -> list[dict]:
        xml = self.call("POST", f"/ISAPI/Traffic/channels/{channel}/vehicleDetect/plates", f"<AfterTime><picTime>{after}</picTime></AfterTime>")
        out = []
        for node in ET.fromstring(xml).iter():
            if node.tag.split("}")[-1] == "Plate":
                out.append({c.tag.split("}")[-1]: (c.text or "").strip() for c in node})
        return out

    def open_barrier(self, channel: int):
        self.call("PUT", f"/ISAPI/Parking/channels/{channel}/barrierGate", "<BarrierGate><ctrlMode>open</ctrlMode></BarrierGate>")


def clean_plate(text) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(text or "").upper())[:20]


def parse_time(text: str) -> datetime | None:
    text = text.strip().replace("Z", "+00:00")
    for form in ("%Y-%m-%dT%H:%M:%S%z", "%Y%m%dT%H%M%S%z", "%Y-%m-%dT%H:%M:%S.%f%z", "%Y-%m-%dT%H:%M:%S", "%Y%m%dT%H%M%S"):
        try:
            t = datetime.strptime(text, form)
            return t if t.tzinfo else t.replace(tzinfo=BAHRAIN)
        except ValueError:
            pass
    return None


class Gateway:
    def __init__(self, config: configparser.ConfigParser, folder: Path = HERE):
        self.config, self.file = config, folder / "state.json"
        self.url, self.key = config["server"]["url"].strip().rstrip("/"), config["server"]["key"].strip()
        self.lock = threading.RLock()
        self.state = {"plan": None, "held": {}, "since": {}, "outbox": [], "seen": {}}
        try:
            self.state.update(json.loads(self.file.read_text("utf-8")))
        except FileNotFoundError:
            pass
        except ValueError:
            log.warning("state.json could not be read; starting again")
        self.status: dict[int, dict] = {}
        self.jobs: list[dict] = []
        self.done: list[dict] = []
        self.busy: set[int] = set()
        self.wait_until: dict[str, float] = {}
        self.last_plate: dict[tuple, float] = {}
        self.dirty = False

    # ---- website ----
    def server(self, method: str, path: str, body=None):
        req = urllib.request.Request(self.url + path, data=json.dumps(body).encode() if body is not None else None, method=method,
                                     headers={"Content-Type": "application/json", "X-Gateway-Key": self.key})
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read())

    def save(self):
        with self.lock:
            if not self.dirty:
                return
            temp = self.file.with_suffix(".tmp")
            temp.write_text(json.dumps(self.state), "utf-8")
            temp.replace(self.file)
            self.dirty = False

    def get_plan(self):
        plan = self.server("GET", "/gateway/plan")
        with self.lock:
            self.state["plan"], self.dirty = plan, True

    def get_commands(self):
        for c in self.server("GET", "/gateway/commands"):
            with self.lock:
                if c["id"] not in self.busy:
                    self.busy.add(c["id"])
                    self.jobs.append(c)

    def send_report(self):
        with self.lock:
            entries, done = self.state["outbox"][:500], list(self.done)
            devices = [{"id": i, **v} for i, v in self.status.items()]
        self.server("POST", "/gateway/report", {"devices": devices, "entries": entries, "done": done})
        with self.lock:  # removed only after the website has them
            if entries:
                self.state["outbox"], self.dirty = self.state["outbox"][len(entries):], True
            self.done = self.done[len(done):]

    # ---- devices ----
    def devices(self) -> list[dict]:
        return list((self.state["plan"] or {}).get("devices", []))

    def link(self, d: dict) -> Hikvision:
        name = f"device {d['id']}"
        if not self.config.has_section(name) or not self.config[name].get("password", "").strip():
            raise DeviceError(f"Add the username and password under [{name}] in config.ini on the gateway PC")
        return Hikvision(d["host"], self.config[name].get("username", "admin").strip(), self.config[name]["password"].strip())

    def guard(self, group: list[dict], work):
        """Run something on a device and keep its state for the website."""
        host = group[0]["host"]
        if time.time() < self.wait_until.get(host, 0):
            return
        try:
            work(self.link(group[0]))
            error = None
        except WrongPassword as e:
            self.wait_until[host], error = time.time() + WRONG_PASSWORD_WAIT, str(e)
        except DeviceError as e:
            error = str(e)
        except Exception as e:  # an answer in an unexpected form must not stop the other devices
            log.exception("Device %s", host)
            error = f"Unexpected answer from the device: {type(e).__name__}"
        with self.lock:
            for d in group:
                before = self.status.get(d["id"], {})
                if error and before.get("error") != error:
                    log.warning("%s: %s", d["name"], error)
                self.status[d["id"]] = {**before, "error": error}

    def run_jobs(self, group: list[dict]):
        """Open now, asked for on the website."""
        ids = {d["id"]: d for d in group}
        while True:
            with self.lock:
                job = next((j for j in self.jobs if j["device_id"] in ids), None)
                if job is None:
                    return
                self.jobs.remove(job)
            d = ids[job["device_id"]]
            try:
                hik = self.link(d)
                hik.open_door(d["door_no"]) if d["kind"] == "door" else hik.open_barrier(d["door_no"])
                result = "Opened"
            except DeviceError as e:
                result = str(e)
            with self.lock:
                self.done.append({"id": job["id"], "result": result})

    def sync_door(self, hik: Hikvision, group: list[dict]):
        """Give the door what changed since last time. People added to the device by hand are never touched."""
        doors = sorted({d["door_no"] for d in group})
        host = group[0]["host"]
        want = {}  # each door has its own entry mode, so a person may be allowed at one door only
        for p in self.state["plan"]["people"]:
            mine = sorted({d["door_no"] for d in group if "devices" not in p or d["id"] in p["devices"]})
            if mine:
                old = want.get(p["id"])
                want[p["id"]] = {**{k: v for k, v in p.items() if k != "devices"}, "end": max(p["end"], old["end"]) if old else p["end"], "doors": sorted({*mine, *(old["doors"] if old else [])})}
        held = self.state["held"].setdefault(host, {})
        gone = [i for i, p in held.items() if i not in want or (want[i]["card"], want[i].get("chip")) != (p["card"], p.get("chip"))]
        for i in gone:
            hik.delete_person(i)
            with self.lock:
                held.pop(i)
                self.dirty = True
        for i, p in want.items():
            if held.get(i) != p:
                hik.save_person(p, p["doors"])
                with self.lock:
                    held[i], self.dirty = p, True
                self.run_jobs(group)  # a long first update must not delay "open now"
        with self.lock:
            for d in group:
                self.status.setdefault(d["id"], {})["synced"] = len(held)

    def add_entry(self, entry: dict):
        with self.lock:
            self.state["outbox"].append(entry)
            self.dirty = True

    def read_door(self, hik: Hikvision, group: list[dict]):
        host, now = group[0]["host"], datetime.now(BAHRAIN)
        since = self.state["since"].get(host) or now.isoformat(timespec="seconds")
        seen = set(self.state["seen"].get(host, []))
        by_door = {d["door_no"]: d["id"] for d in group}
        latest, fresh = since, []
        for e in hik.door_events(since, (now + timedelta(minutes=5)).isoformat(timespec="seconds")):
            uid = f"{group[0]['id']}:{e.get('serialNo')}:{e.get('time')}"
            at = parse_time(str(e.get("time", "")))
            if at is None:
                continue
            fresh.append(uid)
            if at > parse_time(latest):
                latest = at.isoformat(timespec="seconds")
            if uid in seen or not (e.get("employeeNoString") or e.get("cardNo")):
                continue  # door opened, door closed and so on
            ok = e.get("minor") in PASSED
            self.add_entry({"uid": uid, "device_id": by_door.get(e.get("doorNo"), group[0]["id"]), "at": at.isoformat(),
                            "person": e.get("employeeNoString") or None, "card": e.get("cardNo") or None, "allowed": ok})
        with self.lock:
            self.state["since"][host], self.state["seen"][host], self.dirty = latest, fresh, True

    def read_plates(self, hik: Hikvision, d: dict):
        """The camera reads a plate; this PC decides from the list and opens the barrier."""
        key, now = f"plate{d['id']}", datetime.now(BAHRAIN)
        after = self.state["since"].get(key) or now.strftime("%Y%m%dT%H%M%S+0300")
        rows = sorted(hik.plates(d["door_no"], after), key=lambda r: r.get("picName", ""))
        for r in rows:
            plate, at = clean_plate(r.get("plateNumber")), parse_time(r.get("captureTime", "")) or now
            with self.lock:
                self.state["since"][key], self.dirty = r.get("picName") or after, True
            if not plate or plate == "UNKNOWN" or time.time() - self.last_plate.get((d["id"], plate), 0) < 10:
                continue
            self.last_plate[(d["id"], plate)] = time.time()
            known = d.get("plates", self.state["plan"]["plates"]).get(plate)
            ok = d["direction"] == "out" or bool(known and known["end"] >= str(now.date()))
            note = "Exit" if d["direction"] == "out" else "OK" if ok else "Not on the allowed list"
            if ok and abs((now - at).total_seconds()) > 60:
                note, ok = "Read too late, barrier not opened", False
            if ok:
                hik.open_barrier(d["door_no"])
            self.add_entry({"uid": f"{d['id']}:{plate}:{at.isoformat()}", "device_id": d["id"], "at": at.isoformat(), "plate": plate,
                            "person": f"M{known['member_id']}" if known else None, "allowed": ok, "note": note})

    # ---- running ----
    def groups(self) -> list[list[dict]]:
        out: dict = {}
        for d in self.devices():
            out.setdefault((d["kind"], d["host"], d["id"] if d["kind"] == "anpr" else 0), []).append(d)
        return list(out.values())

    def door_work(self, group):
        def work(hik):
            self.run_jobs(group)
            self.sync_door(hik, group)
            self.read_door(hik, group)
        self.guard(group, work)

    def plate_work(self, group):
        def work(hik):
            self.run_jobs(group)
            self.read_plates(hik, group[0])
        self.guard(group, work)

    def once(self):
        """One full round, used by the tests and by `--once`."""
        self.get_plan()
        self.get_commands()
        for g in self.groups():
            self.door_work(g) if g[0]["kind"] == "door" else self.plate_work(g)
        self.send_report()
        self.save()

    def device_thread(self, key):
        next_log = 0.0
        while True:
            group = next((g for g in self.groups() if self.group_key(g) == key), None)
            if group is None:
                return  # removed on the website
            if group[0]["kind"] == "anpr":
                self.plate_work(group)
                time.sleep(PLATE_SECONDS)
                continue
            if any(j["device_id"] in {d["id"] for d in group} for j in list(self.jobs)):
                self.run_jobs(group)
            if time.time() >= next_log:
                self.door_work(group)
                next_log = time.time() + DOOR_LOG_SECONDS
            time.sleep(1)

    @staticmethod
    def group_key(g):
        return json.dumps(sorted((d["id"], d["kind"], d["host"]) for d in g))

    def run(self):
        threads: dict[str, threading.Thread] = {}
        next_plan, last_error = 0.0, None
        while True:
            try:
                if time.time() >= next_plan:
                    self.get_plan()
                    next_plan = time.time() + PLAN_SECONDS
                self.get_commands()
                self.send_report()
                if last_error:
                    log.info("Connected to the website again")
                last_error = None
            except Exception as e:  # keep the gates working while the internet or the website is down
                text = "The website refused the key in config.ini" if getattr(e, "code", 0) == 401 else f"Website not reached: {e}"
                if text != last_error:
                    log.warning(text)
                last_error = text
            for g in self.groups():
                key = self.group_key(g)
                if key not in threads or not threads[key].is_alive():
                    threads[key] = threading.Thread(target=self.device_thread, args=(key,), daemon=True)
                    threads[key].start()
            self.save()
            time.sleep(COMMAND_SECONDS)


def main():
    config = configparser.ConfigParser(interpolation=None)
    if not config.read(HERE / "config.ini", "utf-8-sig"):
        sys.exit("config.ini is missing. Download the gateway again from the Access control page.")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", handlers=[
        logging.StreamHandler(), logging.handlers.RotatingFileHandler(HERE / "gateway.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")])
    g = Gateway(config)
    log.info("BKS gateway started for %s", g.url)
    g.once() if "--once" in sys.argv else g.run()


if __name__ == "__main__":
    main()
