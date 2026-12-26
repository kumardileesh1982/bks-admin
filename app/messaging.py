"""Message texts, the email queue and its daily limit.

Email: at most `msg_email_limit` a day (500), counting every email the system sends. The rest wait for the next day.
WhatsApp: opens with the text ready, and staff press send. Automatic sending is only through the official API (whatsapp.py). SMS: through the provider in SMS_URL.
"""
from __future__ import annotations

import json
import logging
import os
import re
import smtplib
import threading
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from . import mailer, models as m, whatsapp, wishes
from .billing import ZERO
from .groups import quiet
from .reports import dues

TEXTS = {
    "due": ("Due reminder", "BKS subscription reminder", "Dear [name],\n\nYour BKS subscription is due.\n[details]\n\nTotal due: BD [amount]\n\nPlease pay at the BKS office. If you have already paid, please ignore this message.\n\nThank you.\nBahrain Keraleeya Samajam"),
    "receipt": ("Receipt", "BKS receipt [receipt]", "Dear [name],\n\nWe received BD [amount]. Receipt [receipt].\nSee or download it here: [link]\n\nThank you.\nBahrain Keraleeya Samajam"),
    "welcome": ("Welcome", "Welcome to Bahrain Keraleeya Samajam", "Dear [name],\n\nWelcome to Bahrain Keraleeya Samajam. Your membership number is [number].\nOpen the BKS Elite app here: [link]\nSign in with this email address.\n\nThank you.\nBahrain Keraleeya Samajam"),
    "issue": ("Book issued", "BKS Library: books issued, receipt [receipt]", "Dear [name],\n\nThese books are issued to you on [date]:\n[books]\n\nPlease return them on or before the due date.\n\nBahrain Keraleeya Samajam Library"),
    "return": ("Book returned", "BKS Library: books returned, receipt [receipt]", "Dear [name],\n\nWe received these books on [date]:\n[books]\n\n[left]\n\nBahrain Keraleeya Samajam Library"),
    "code": ("Login code", "BKS login code", "Your BKS login code is [code]. It works for 10 minutes. Do not share it."),
    "birthday": ("Birthday wishes", "Happy birthday from BKS", "Dear [name],\n\nHappy birthday! We wish you good health and happiness.\n\nBahrain Keraleeya Samajam"),
    "wedding": ("Wedding anniversary wishes", "Happy wedding anniversary from BKS", "Dear [name],\n\nHappy wedding anniversary to you and your family!\n\nBahrain Keraleeya Samajam"),
    "profile": ("Profile update reminder", "Please update your BKS details", "Dear [name],\n\nSome of your details are missing in our records:\n[missing]\n\nPlease send them to the BKS office, or visit us. Your membership number is [number].\n\nThank you.\nBahrain Keraleeya Samajam"),
}
BULK = ("due", "profile", "birthday", "wedding", "welcome")  # never sent to a category without messages. One message sent by hand still goes
SETTINGS = {  # key: (label, default, lowest, highest)
    "msg_email_on": ("Email", "1", 0, 1), "msg_whatsapp_on": ("WhatsApp", "1", 0, 1), "msg_sms_on": ("SMS", "0", 0, 1),
    "msg_email_limit": ("Emails a day", "500", 1, 2000), "msg_whatsapp_limit": ("WhatsApp messages a day", "100", 1, 1000),
    "msg_auto": ("Start reminders automatically every month", "0", 0, 1), "msg_auto_day": ("Day of the month", "5", 1, 28),
    "msg_auto_months": ("Remind when at least this many months are due", "1", 1, 60), "msg_gap": ("Days before the same member is reminded again", "25", 1, 365),
    "msg_pause": ("Reminders paused", "0", 0, 1), "msg_receipt_auto": ("Email every receipt by itself", "0", 0, 1), "msg_welcome_auto": ("Email a welcome to every new member", "0", 0, 1),
    "msg_due_on": ("Due reminders", "1", 0, 1), "msg_issue_on": ("Email when books are issued", "1", 0, 1), "msg_return_on": ("Email when books are returned", "1", 0, 1),
    "msg_code_on": ("Email the login code", "1", 0, 1), "msg_profile_on": ("Profile update reminders", "1", 0, 1), "msg_profile_auto": ("Send profile reminders automatically", "0", 0, 1),
    "msg_birthday_on": ("Email birthday wishes", "0", 0, 1), "msg_wedding_on": ("Email wedding anniversary wishes", "0", 0, 1),
    **{f"msg_wa_{k}": (f"{v[0]} by WhatsApp", "0", 0, 1) for k, v in whatsapp.TEMPLATES.items()},
    "msg_profile_day": ("Day of the month", "15", 1, 28), "msg_profile_gap": ("Days before the same member is reminded again", "180", 7, 730),
}


def number(s: Session, key: str) -> int:
    row = s.get(m.Setting, key)
    return int(row.value) if row else int(SETTINGS[key][1])


def words(s: Session, key: str) -> tuple[str, str]:
    row = s.get(m.MessageText, key)
    return (row.subject, row.body) if row else TEXTS[key][1:]


def fill(template: str, values: dict[str, str]) -> str:
    return re.sub(r"\[([a-z ]+)\]", lambda x: str(values.get(x[1], x[0])), template)


def write(s: Session, key: str, values: dict[str, str]) -> tuple[str, str]:
    subject, body = words(s, key)
    return fill(subject, values)[:200], fill(body, values)[:3000]


def site(s: Session) -> str:
    row = s.get(m.Setting, "site_url")
    return os.getenv("RENDER_EXTERNAL_URL", "").rstrip("/") or (row.value if row else "")


def phone(raw: str | None) -> str | None:
    d = re.sub(r"\D", "", raw or "").lstrip("0")
    return "973" + d if len(d) == 8 else d if 10 <= len(d) <= 15 else None


def whatsapp_link(to: str, body: str) -> str:
    return f"https://wa.me/{to}?text={urllib.parse.quote(body)}"


def sent_today(s: Session, channel: str, day: date) -> int:
    return s.scalar(select(func.count()).select_from(m.Message).where(m.Message.channel == channel, m.Message.sent_day == day, m.Message.status == "sent"))


def note_sent(s: Session, kind: str, to: str, who: str, member_id: int | None, day: date):
    """Count an email that goes out by another way, such as a login code. Its text is not kept."""
    s.add(m.Message(channel="email", kind=kind, to=to[:200], member_id=member_id, status="sent", created=day, sent_day=day, created_by=who))


def queue(s: Session, kind: str, to: str, who: str, member_id: int | None, day: date, subject: str | None = None, body: str | None = None, channel: str = "email") -> m.Message:
    x = m.Message(channel=channel, kind=kind, to=to[:200], member_id=member_id, subject=subject, body=body, status="queued", created=day, created_by=who)
    s.add(x)
    return x


# ---- WhatsApp through the official API -----------------------------------
def template(s: Session, kind: str) -> tuple[str, str]:
    """The template name and language, as approved by Meta."""
    row, lang = s.get(m.Setting, "wa_name:" + kind), s.get(m.Setting, "wa_lang")
    return row.value if row else whatsapp.TEMPLATES[kind][1], lang.value if lang else "en"


def queue_whatsapp(s: Session, kind: str, mobile: str | None, values: dict | None, who: str, member_id: int | None, day: date, always: bool = False) -> bool:
    """Put a message in the queue when this kind is on. A due reminder gets its amount only when it is sent."""
    to = phone(mobile)
    if not to or not whatsapp.ready() or not number(s, "msg_whatsapp_on") or not (always or number(s, "msg_wa_" + kind)):
        return False
    queue(s, kind, to, who, member_id, day, body=json.dumps([str(values.get(k, "")) for k in whatsapp.TEMPLATES[kind][2]]) if values else None, channel="whatsapp")
    return True


def send_whatsapp(s: Session, day: date, most: int = 20) -> int:
    """Send what is waiting, within the limit of the day. Each one is saved at once, so nobody gets it twice."""
    wait = s.get(m.Setting, "wa_retry")
    if not whatsapp.ready() or not number(s, "msg_whatsapp_on") or wait and int(wait.value) > time.time():
        return 0
    silent = quiet(s, "whatsapp")
    people, done, problem, room = None, 0, "", min(most, number(s, "msg_whatsapp_limit") - sent_today(s, "whatsapp", day))
    q = select(m.Message).where(m.Message.channel == "whatsapp", m.Message.status == "queued").order_by((m.Message.kind == "due").asc(), m.Message.id).limit(1)
    if number(s, "msg_pause"):
        q = q.where(m.Message.kind != "due")
    while done < room and _claim(s, 740018):
        x = s.scalar(q)
        if x is None:
            break
        if x.kind in BULK and x.member_id in silent and not (x.kind == "due" and x.body):  # with a text: sent by hand to one person
            x.status, x.note = "skipped", "This category gets no WhatsApp"
            s.commit()
            continue
        values = json.loads(x.body) if x.body else None
        if x.kind == "due" and values is None:
            people = owing(s, day) if people is None else people
            x = s.get(m.Message, x.id)
            member = s.get(m.Member, x.member_id)
            owed = people.get(member.member_number) if member else None
            if owed is None:
                x.status, x.note = "skipped", "Nothing is due any more"
                s.commit()
                continue
            v = due_values(member.member_number, owed)
            values = [v[k] for k in whatsapp.TEMPLATES["due"][2]]
        try:
            whatsapp.send(x.to, *template(s, x.kind), values or [])
            x.status, x.sent_day, x.note, x.body = "sent", day, "By the system", json.dumps(values)
            done += 1
        except whatsapp.Refused as e:
            x.status, x.note = "failed", str(e)
        except whatsapp.Stop as e:
            logging.warning("WhatsApp stopped")
            problem = str(e)[:200]
            s.merge(m.Setting(key="wa_retry", value=str(int(time.time()) + 900)))
        s.commit()
        if problem:
            break
    if done or problem:
        s.merge(m.Setting(key="wa_error", value=problem))
    s.commit()
    return done


# ---- due reminders -------------------------------------------------------
def owing(s: Session, day: date) -> dict[str, dict]:
    """Active members with dues, one entry for each member number."""
    out: dict[str, dict] = {}
    for r in dues(s, day, day):
        x = out.setdefault(r["member_number"], {"name": r["name"], "email": (r["email"] or "").strip(), "mobile": r["mobile"], "months": 0, "due": ZERO, "lines": []})
        x["months"], x["due"] = max(x["months"], r["months"]), x["due"] + r["due"]
        x["lines"].append(f"{r['subscription']}: paid up to {r['paid_up_to']:%d/%m/%Y}, {r['months']} month{'s' if r['months'] != 1 else ''}, BD {r['due']:.3f}")
    return out


def due_values(number_: str, x: dict) -> dict[str, str]:
    return {"name": x["name"], "number": number_, "amount": f"{x['due']:.3f}", "details": "\n".join(x["lines"]), "paid up to": x["lines"][0].split("paid up to ")[1].split(",")[0]}


def to_remind(s: Session, day: date, months: int) -> dict:
    people = {n: x for n, x in owing(s, day).items() if x["months"] >= months}
    ids = dict(s.execute(select(m.Member.member_number, m.Member.id)).all())
    since = day - timedelta(days=number(s, "msg_gap"))
    recent = set(s.scalars(select(m.Message.member_id).where(m.Message.kind == "due", (m.Message.status == "queued") | (m.Message.status == "sent") & (m.Message.sent_day > since))))
    no_mail, no_wa = quiet(s, "email"), quiet(s, "whatsapp")  # categories without messages, such as VIP
    good = lambda e: re.fullmatch(r"[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+", e)
    return {"ready": [(ids[n], x["email"]) for n, x in people.items() if good(x["email"]) and ids[n] not in recent and ids[n] not in no_mail],
            "no_email": [{"number": n, "name": x["name"], "mobile": x["mobile"], "due": f"{x['due']:.3f}"} for n, x in people.items() if not good(x["email"]) and ids[n] not in no_wa],
            "whatsapp": [(ids[n], x["mobile"]) for n, x in people.items() if phone(x["mobile"]) and ids[n] not in recent and ids[n] not in no_wa],
            "quiet": sum(1 for n in people if ids[n] in no_mail | no_wa),
            "recent": sum(1 for n, x in people.items() if ids[n] in recent and good(x["email"]))}


def start_reminders(s: Session, day: date, months: int, who: str) -> int:
    x, ids = to_remind(s, day, months), set()
    for member_id, email in x["ready"] if mailer.ready() and number(s, "msg_email_on") else []:
        queue(s, "due", email, who, member_id, day)
        ids.add(member_id)
    for member_id, mobile in x["whatsapp"]:
        if queue_whatsapp(s, "due", mobile, None, who, member_id, day):
            ids.add(member_id)
    return len(ids)


# ---- profile update reminders --------------------------------------------
DETAILS = {"cpr": "CPR number", "mobile": "Mobile number", "whatsapp": "WhatsApp number", "date_of_birth": "Date of birth", "address_bahrain": "Bahrain address", "address_india": "India address",
           "blood_group": "Blood group", "education": "Highest education", "profession": "Profession", "emergency_bahrain": "Emergency contact in Bahrain", "emergency_india": "Emergency contact in India"}
GOOD = r"[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+"


def profile_ready(s: Session, day: date) -> list[tuple[m.Member, list[str]]]:
    """Active members with an email whose details are not complete, and who were not reminded lately."""
    since = day - timedelta(days=number(s, "msg_profile_gap"))
    recent = set(s.scalars(select(m.Message.member_id).where(m.Message.kind == "profile", (m.Message.status == "queued") | (m.Message.status == "sent") & (m.Message.sent_day > since))))
    no_mail = quiet(s, "email")
    family: dict[int, list[str]] = {}
    for f in s.scalars(select(m.FamilyMember).where(m.FamilyMember.active, m.FamilyMember.date_of_birth.is_(None))):
        family.setdefault(f.member_id, []).append(f"Date of birth of {f.name}")
    out = []
    for x in s.scalars(select(m.Member).where(m.Member.status == "active", m.Member.email.is_not(None))):
        if x.id in recent or x.id in no_mail or not re.fullmatch(GOOD, (x.email or "").strip()):
            continue
        missing = [label for k, label in DETAILS.items() if not (getattr(x, k, None) or (x.extra or {}).get(k))] + family.get(x.id, [])
        if missing:
            out.append((x, missing))
    return out


def start_profile(s: Session, day: date, who: str) -> int:
    rows = profile_ready(s, day)
    for x, missing in rows:
        queue(s, "profile", x.email.strip(), who, x.id, day, *write(s, "profile", {"name": x.name, "number": x.member_number, "missing": "\n".join("- " + v for v in missing)}))
    return len(rows)


# ---- sending -------------------------------------------------------------
def _claim(s: Session, key: int = 740015) -> bool:
    """Only one copy of the program sends at a time, also while Render replaces the old version by the new."""
    return s.get_bind().dialect.name != "postgresql" or s.scalar(text("select pg_try_advisory_xact_lock(:k)"), {"k": key})


def send_waiting(s: Session, day: date, most: int = 30) -> int:
    """Send what is waiting, within the limit of the day. Receipts first, then reminders."""
    wait = s.get(m.Setting, "msg_retry")
    if not mailer.ready() or not number(s, "msg_email_on") or wait and int(wait.value) > time.time() or not _claim(s):
        return 0
    room = min(most, number(s, "msg_email_limit") - sent_today(s, "email", day))
    if room <= 0:
        return 0
    q = select(m.Message).where(m.Message.channel == "email", m.Message.status == "queued")
    if number(s, "msg_pause"):
        q = q.where(m.Message.kind.not_in(("due", "profile")))
    off = [k for k in ("due", "profile") if not number(s, f"msg_{k}_on")]
    if off:
        q = q.where(m.Message.kind.not_in(off))
    rows = s.scalars(q.order_by(m.Message.kind.in_(("due", "profile")).asc(), (m.Message.kind == "profile").asc(), m.Message.id).limit(room)).all()
    if not rows:
        return 0
    todo, people, silent = [], None, quiet(s, "email")
    for x in rows:
        if x.kind in BULK and x.member_id in silent:  # put in the category after the message was prepared
            x.status, x.note = "skipped", "This category gets no email"
            continue
        if x.kind != "due":
            todo.append((x, x.subject, x.body))
            continue
        people = owing(s, day) if people is None else people
        x = s.get(m.Message, x.id)
        member = s.get(m.Member, x.member_id)
        owed = people.get(member.member_number) if member else None
        if owed is None:
            x.status, x.note = "skipped", "Nothing is due any more"
            continue
        todo.append((x, *write(s, "due", due_values(member.member_number, owed))))
    done, problem = 0, ""
    try:
        if todo:
            with mailer.Post() as post:
                for x, subject, body in todo:
                    try:
                        post.send(x.to, subject, body)
                        x.status, x.sent_day, x.subject, x.body = "sent", day, subject, body
                        done += 1
                    except (smtplib.SMTPRecipientsRefused, smtplib.SMTPNotSupportedError, ValueError):
                        x.status, x.note = "failed", "The address was refused"
    except (smtplib.SMTPException, OSError) as e:  # the mail account or the connection has a problem: keep what was sent, try the rest later
        logging.warning("Email stopped: %s", type(e).__name__)
        problem = "The mail account refused the login. Check SMTP_USER and SMTP_PASSWORD in Render." if isinstance(e, smtplib.SMTPAuthenticationError) else f"{type(e).__name__}: {e}"[:200]
        s.merge(m.Setting(key="msg_retry", value=str(int(time.time()) + 900)))
    s.merge(m.Setting(key="msg_error", value=problem))
    s.commit()
    return done


def automatic(s: Session, now: datetime):
    """Once a month, on the chosen day after 09:00, when the admin switched it on."""
    day, month = now.date(), f"{now:%Y-%m}"
    _profile_automatic(s, now)
    _wishes_automatic(s, now)
    row = s.get(m.Setting, "msg_auto_last")
    if not number(s, "msg_auto") or not number(s, "msg_due_on") or day.day < number(s, "msg_auto_day") or now.hour < 9 or row and row.value == month:
        return
    n = start_reminders(s, day, number(s, "msg_auto_months"), "automatic")
    s.merge(m.Setting(key="msg_auto_last", value=month))
    s.add(m.AuditLog(who="automatic", entity="message", entity_id="0", action="reminders", after={"members": n}))
    s.commit()


def _profile_automatic(s: Session, now: datetime):
    month, row = f"{now:%Y-%m}", s.get(m.Setting, "msg_profile_last")
    if not number(s, "msg_profile_auto") or not number(s, "msg_profile_on") or now.day < number(s, "msg_profile_day") or now.hour < 9 or row and row.value == month:
        return
    n = start_profile(s, now.date(), "automatic")
    s.merge(m.Setting(key="msg_profile_last", value=month))
    s.add(m.AuditLog(who="automatic", entity="message", entity_id="0", action="profile_reminders", after={"members": n}))
    s.commit()


def _wishes_automatic(s: Session, now: datetime):
    """Every morning after 08:00: birthday and wedding wishes, for the kinds that are on."""
    day, row = now.date(), s.get(m.Setting, "msg_wish_last")
    if now.hour < 8 or row and row.value == str(day):
        return
    n, no_mail, no_wa = 0, quiet(s, "email"), quiet(s, "whatsapp")
    for kind in ("birthday", "wedding"):
        email = number(s, f"msg_{kind}_on") and number(s, "msg_email_on") and mailer.ready()
        if not email and not number(s, "msg_wa_" + kind):
            continue
        for x, _ in wishes.find(s, kind, [day]):
            values = {"name": x.name, "number": x.member_number}
            if email and x.id not in no_mail and re.fullmatch(GOOD, (x.email or "").strip()):
                queue(s, kind, x.email.strip(), "automatic", x.id, day, *write(s, kind, values))
                n += 1
            if x.id not in no_wa:
                n += queue_whatsapp(s, kind, x.whatsapp or x.mobile, values, "automatic", x.id, day)
    s.merge(m.Setting(key="msg_wish_last", value=str(day)))
    if n:
        s.add(m.AuditLog(who="automatic", entity="message", entity_id="0", action="wishes", after={"messages": n}))
    s.commit()


def worker(session_factory, now, stop: threading.Event):
    """Runs beside the website: every minute it looks at the queue."""
    while not stop.wait(60):
        try:
            with session_factory() as s:
                automatic(s, now())
                send_waiting(s, now().date())
                send_whatsapp(s, now().date())
        except Exception:
            logging.exception("Messages")


# ---- SMS -----------------------------------------------------------------
def sms_ready() -> bool:
    return "{to}" in os.getenv("SMS_URL", "") and "{text}" in os.getenv("SMS_URL", "")


def send_sms(to: str, body: str):
    """SMS_URL is the provider's address with {to}, {text} and, if it needs one, {key} for SMS_KEY."""
    url = os.environ["SMS_URL"]
    for k, v in (("to", to), ("text", body), ("key", os.getenv("SMS_KEY", ""))):
        url = url.replace("{" + k + "}", urllib.parse.quote(v, safe=""))
    if not url.startswith("https://"):
        raise ValueError("SMS_URL must start with https://")
    with urllib.request.urlopen(url, timeout=20) as r:
        if r.status >= 300:
            raise OSError(f"The SMS provider answered {r.status}")
