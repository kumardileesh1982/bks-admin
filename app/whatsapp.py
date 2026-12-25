"""WhatsApp messages through Meta's official Cloud API, so the BKS number is not blocked for automatic sending.

In Render: WHATSAPP_TOKEN (permanent token of a system user) and WHATSAPP_PHONE_ID (the phone number ID, not the number).
A message that BKS starts must be a template that Meta approved. The texts below are what to submit; {{1}}, {{2}} are filled in this order.
"""
import json
import os
import re
import urllib.error
import urllib.request

VERSION = os.getenv("WHATSAPP_VERSION", "v26.0")
# kind: (label, starting template name, the values for {{1}}, {{2}}, ..., the text to submit to Meta)
TEMPLATES = {
    "due": ("Due reminder", "bks_due_reminder", ["name", "number", "amount", "paid up to"],
            "Dear {{1}}, your BKS membership number {{2}} has BD {{3}} due. It is paid up to {{4}}. Please pay at the BKS office. If you have already paid, please ignore this message."),
    "receipt": ("Receipt", "bks_receipt", ["name", "amount", "receipt", "link"], "Dear {{1}}, we received BD {{2}}. Your receipt number is {{3}}. See it here: {{4}} Thank you."),
    "welcome": ("Welcome", "bks_welcome", ["name", "number"], "Dear {{1}}, welcome to Bahrain Keraleeya Samajam. Your membership number is {{2}}. We are happy to have you with us."),
    "birthday": ("Birthday wishes", "bks_birthday", ["name"], "Dear {{1}}, happy birthday! Best wishes from Bahrain Keraleeya Samajam."),
    "wedding": ("Wedding anniversary wishes", "bks_anniversary", ["name"], "Dear {{1}}, happy wedding anniversary to you and your family! Best wishes from Bahrain Keraleeya Samajam."),
}
ONE_PERSON = {131026, 131021, 131009, 131008, 130472, 131049, 131050, 100}  # this number or message only; go on with the next person


class Stop(Exception):
    """The account has a problem, such as an old token or no payment method: stop, and try later."""


class Refused(Exception):
    """Only this message did not go."""


def ready() -> bool:
    return bool(os.getenv("WHATSAPP_TOKEN") and os.getenv("WHATSAPP_PHONE_ID"))


def send(to: str, template: str, language: str, values: list[str]):
    clean = [re.sub(r"\s+", " ", str(v)).strip()[:900] or "-" for v in values]  # Meta refuses new lines and empty values
    body = {"messaging_product": "whatsapp", "to": to, "type": "template", "template": {"name": template, "language": {"code": language}, "components": [
        {"type": "body", "parameters": [{"type": "text", "text": v} for v in clean]}]}}
    ask = urllib.request.Request(f"https://graph.facebook.com/{VERSION}/{os.environ['WHATSAPP_PHONE_ID']}/messages", data=json.dumps(body).encode(),
                                 headers={"Authorization": "Bearer " + os.environ["WHATSAPP_TOKEN"], "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(ask, timeout=20):
            return
    except urllib.error.HTTPError as e:
        try:
            error = json.loads(e.read().decode()).get("error", {})
        except ValueError:
            error = {}
        code, text = error.get("code"), str(error.get("message") or f"Meta answered {e.code}")[:250]
        raise (Refused if code in ONE_PERSON else Stop)(text)
    except OSError as e:
        raise Stop(f"No connection to WhatsApp ({type(e).__name__})")
