"""The Wi-Fi hardware. Only this file knows a brand. The rest of the module uses the three actions of `Hardware`.

To support another brand: write a class with allow, stop and look, and add it to KINDS.
The keys and addresses are in the environment of the server (Render), never in the database or on a page.
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass


class Problem(Exception):
    """The hardware did not do it. The text is shown to the office."""


class NotThere(Problem):
    """The device is not connected to the Wi-Fi now."""


@dataclass
class Look:
    online: bool
    allowed: bool = False
    down: int | None = None  # bytes since it was allowed; nothing when the hardware does not say
    up: int | None = None


class Hardware:
    name = "None"
    real = False

    def missing(self) -> list[str]:
        """The names of the settings that are still empty in Render."""
        return []

    def test(self) -> str:
        raise Problem("No Wi-Fi hardware is chosen")

    def allow(self, mac: str, minutes: int, mb: int | None, down: int | None, up: int | None):
        """Let a device use the internet, for some minutes, with a data limit and a speed in Mbps."""
        raise Problem("Member Wi-Fi is not started yet")

    def stop(self, mac: str):
        """Take the internet away. A device that is not there any more is not a problem."""

    def look(self, mac: str) -> Look:
        return Look(False)


class Practice(Hardware):
    """No real device: every request works. For trying the pages before the hardware is installed."""
    name = "Practice, no real hardware"

    def test(self) -> str:
        return "Practice works. It gives no real internet."

    def allow(self, mac, minutes, mb, down, up):
        pass

    def look(self, mac):
        return Look(True, True)


class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):  # the key must never follow to another address
        return None


class UniFi(Hardware):
    """Ubiquiti UniFi, through its official Network API (Hotspot > External Portal Server).

    UNIFI_URL      https://api.ui.com/v1/connector/consoles/<console id>  (the cloud connector, no open port at BKS), or the address of the console
    UNIFI_API_KEY  the key made in UniFi
    UNIFI_SITE_ID  only when the console has more than one site
    """
    name = "Ubiquiti UniFi"
    real = True
    WAIT = (0, 1, 2)  # a phone that has just joined may not be in the list yet
    _site: dict[str, str] = {}

    def missing(self):
        return [k for k in ("UNIFI_URL", "UNIFI_API_KEY") if not os.getenv(k, "").strip()]

    def _call(self, method: str, path: str, body: dict | None = None) -> dict:
        if self.missing():
            raise Problem("Add " + " and ".join(self.missing()) + " in Render first")
        base = os.environ["UNIFI_URL"].strip().rstrip("/")
        if not base.startswith("https://"):
            raise Problem("UNIFI_URL must start with https://")
        ask = urllib.request.Request(f"{base}/proxy/network/integration/v1{path}", method=method, data=json.dumps(body).encode() if body else None,
                                     headers={"X-API-KEY": os.environ["UNIFI_API_KEY"].strip(), "Content-Type": "application/json", "Accept": "application/json"})
        try:
            with urllib.request.build_opener(_Stay).open(ask, timeout=15) as r:
                raw = r.read()
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                raise Problem("UniFi refused the key. Check UNIFI_API_KEY and its permissions")
            if e.code == 404:
                raise NotThere("UniFi did not find it (404)")
            if e.code == 429:
                raise Problem("UniFi is busy (too many requests). It is tried again")
            raise Problem(f"UniFi answered {e.code}")
        except (OSError, ValueError) as e:
            raise Problem(f"No answer from UniFi ({type(e).__name__})")

    def _site_id(self) -> str:
        fixed = os.getenv("UNIFI_SITE_ID", "").strip()
        if fixed:
            return urllib.parse.quote(fixed, safe="")
        base = os.getenv("UNIFI_URL", "")
        if base not in self._site:
            sites = self._call("GET", "/sites").get("data") or []
            if len(sites) != 1:
                raise Problem(f"UniFi has {len(sites)} sites. Add UNIFI_SITE_ID in Render: " + ", ".join(f"{x.get('name')} = {x.get('id')}" for x in sites)[:250])
            self._site[base] = str(sites[0]["id"])
        return self._site[base]

    def _client(self, mac: str, wait: tuple = (0,)) -> str:
        path = f"/sites/{self._site_id()}/clients?" + urllib.parse.urlencode({"filter": f"macAddress.eq('{mac}')"})
        for seconds in wait:
            time.sleep(seconds)
            found = self._call("GET", path).get("data") or []
            if found:
                return urllib.parse.quote(str(found[0]["id"]), safe="")
        raise NotThere("This device is not connected to the BKS Wi-Fi. Join the Wi-Fi first")

    def test(self):
        self._site.clear()
        site = self._site_id()
        self._call("GET", f"/sites/{site}/clients?limit=1")
        return "Connected to UniFi"

    def allow(self, mac, minutes, mb, down, up):
        body = {"action": "AUTHORIZE_GUEST_ACCESS", "timeLimitMinutes": max(1, minutes)}
        if mb:
            body["dataUsageLimitMBytes"] = min(mb, 1_048_576)
        if down:
            body["rxRateLimitKbps"] = min(down * 1000, 100_000)
        if up:
            body["txRateLimitKbps"] = min(up * 1000, 100_000)
        self._call("POST", f"/sites/{self._site_id()}/clients/{self._client(mac, self.WAIT)}/actions", body)

    def stop(self, mac):
        try:
            self._call("POST", f"/sites/{self._site_id()}/clients/{self._client(mac)}/actions", {"action": "UNAUTHORIZE_GUEST_ACCESS"})
        except NotThere:
            pass

    def look(self, mac):
        try:
            x = self._call("GET", f"/sites/{self._site_id()}/clients/{self._client(mac)}")
        except NotThere:
            return Look(False)
        access = x.get("access") or {}
        usage = (access.get("authorization") or {}).get("usage") or {}
        number = lambda k: int(usage[k]) if isinstance(usage.get(k), (int, float)) else None
        return Look(True, bool(access.get("authorized")), number("rxBytes"), number("txBytes"))


KINDS: dict[str, type[Hardware]] = {"none": Hardware, "practice": Practice, "unifi": UniFi}


def clean_mac(text: str | None) -> str | None:
    d = re.sub(r"[^0-9a-f]", "", (text or "").lower())
    return ":".join(d[i:i + 2] for i in range(0, 12, 2)) if len(d) == 12 and len(text or "") <= 17 and d != "0" * 12 else None
