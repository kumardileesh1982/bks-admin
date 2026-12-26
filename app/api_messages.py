"""Messages and reminders, and the problems members report from the app."""
from datetime import timedelta
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from . import mailer, messaging as g, models as m, whatsapp
from .api_members import get_member, today
from .api_receipts import may_open, token as receipt_token
from .auth import require, require_any
from .deps import SessionLocal, get_db
from .groups import quiet
from .services import audit

router = APIRouter()
SEND, ADMIN = require("messages.send"), require("users.manage")
EMAIL = r"^[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+$"


def _remember_site(request: Request, s: Session):
    s.merge(m.Setting(key="site_url", value=f"{request.headers.get('x-forwarded-proto', request.url.scheme)}://{request.url.netloc}"[:200]))


def send_now():
    """Right after a receipt: do not wait for the next minute."""
    try:
        with SessionLocal() as s:
            g.send_waiting(s, today())
            g.send_whatsapp(s, today())
    except Exception:
        g.logging.exception("Messages")


# ---- overview and settings -----------------------------------------------
@router.get("/messages")
def overview(months: int = 1, user: m.User = Depends(SEND), s: Session = Depends(get_db)):
    day = today()
    x, limit, used = g.to_remind(s, day, max(months, 1)), g.number(s, "msg_email_limit"), g.sent_today(s, "email", day)
    waiting = s.scalar(select(func.count()).select_from(m.Message).where(m.Message.kind == "due", m.Message.status == "queued", m.Message.channel == "email"))
    plan, left, room = [], waiting + len(x["ready"]), max(limit - used, 0)
    for i in range(60):
        if left <= 0:
            break
        if room:
            plan.append({"day": day + timedelta(days=i), "count": min(left, room)})
        left, room = left - room, limit
    error, wa_error = s.get(m.Setting, "msg_error"), s.get(m.Setting, "wa_error")
    wa_on = whatsapp.ready() and g.number(s, "msg_whatsapp_on") and g.number(s, "msg_wa_due")
    return {"ready": len(x["ready"]), "no_email": x["no_email"][:300], "no_email_count": len(x["no_email"]), "recent": x["recent"], "quiet": x["quiet"], "waiting": waiting, "plan": plan,
            "sent_today": used, "limit": limit, "email_ready": mailer.ready(), "sms_ready": g.sms_ready(), "error": error.value if error and error.value else None,
            "wa": {"ready": whatsapp.ready(), "on": bool(wa_on), "people": len(x["whatsapp"]), "error": wa_error.value if wa_error and wa_error.value else None, "limit": g.number(s, "msg_whatsapp_limit"),
                   "waiting": s.scalar(select(func.count()).select_from(m.Message).where(m.Message.channel == "whatsapp", m.Message.status == "queued"))},
            "whatsapp_today": g.sent_today(s, "whatsapp", day), "settings": {k: g.number(s, k) for k in g.SETTINGS}, "profile": len(g.profile_ready(s, day)),
            "profile_waiting": s.scalar(select(func.count()).select_from(m.Message).where(m.Message.kind == "profile", m.Message.status == "queued"))}


@router.get("/messages/settings")
def settings(user: m.User = Depends(ADMIN), s: Session = Depends(get_db)):
    return {"settings": [{"key": k, "label": label, "value": g.number(s, k), "low": low, "high": high} for k, (label, _, low, high) in g.SETTINGS.items()],
            "texts": [{"key": k, "label": g.TEXTS[k][0], "subject": g.words(s, k)[0], "body": g.words(s, k)[1]} for k in g.TEXTS],
            "whatsapp": {"ready": whatsapp.ready(), "language": g.template(s, "due")[1], "templates": [{"kind": k, "label": v[0], "name": g.template(s, k)[0], "text": v[3]} for k, v in whatsapp.TEMPLATES.items()]}}


class Templates(BaseModel):
    language: str = Field(pattern=r"^[a-z]{2}(_[A-Z]{2})?$")
    names: dict[str, str]


@router.put("/messages/whatsapp")
def save_templates(body: Templates, user: m.User = Depends(ADMIN), s: Session = Depends(get_db)):
    """The names of the templates as they were approved in the WhatsApp Manager."""
    for k, v in body.names.items():
        if k not in whatsapp.TEMPLATES or not g.re.fullmatch(r"[a-z0-9_]{1,150}", v):
            raise HTTPException(422, "A template name has only small letters, numbers and _")
        s.merge(m.Setting(key="wa_name:" + k, value=v))
    s.merge(m.Setting(key="wa_lang", value=body.language))
    s.merge(m.Setting(key="wa_retry", value="0"))
    audit(s, user.username, "message", 0, "whatsapp_templates", after=body.names)
    s.commit()
    return {"ok": True}


class WaTest(BaseModel):
    kind: str
    to: str = Field(max_length=30)


@router.post("/messages/whatsapp/test")
def test_whatsapp(body: WaTest, user: m.User = Depends(ADMIN), s: Session = Depends(get_db)):
    if body.kind not in whatsapp.TEMPLATES or not (to := g.phone(body.to)):
        raise HTTPException(422, "Write a correct mobile number with the country code")
    if not whatsapp.ready():
        raise HTTPException(409, "WhatsApp is not set up yet. Add WHATSAPP_TOKEN and WHATSAPP_PHONE_ID in Render.")
    try:
        whatsapp.send(to, *g.template(s, body.kind), [SAMPLE[k] for k in whatsapp.TEMPLATES[body.kind][2]])
    except (whatsapp.Stop, whatsapp.Refused) as e:
        raise HTTPException(502, f"WhatsApp answered: {e}")
    s.add(m.Message(channel="whatsapp", kind="test", to=to, status="sent", note="By the system", created=today(), sent_day=today(), created_by=user.username))
    s.commit()
    return {"ok": True}


@router.put("/messages/settings")
def save_settings(body: dict[str, int], request: Request, user: m.User = Depends(ADMIN), s: Session = Depends(get_db)):
    for k, v in body.items():
        if k not in g.SETTINGS:
            raise HTTPException(422, "Unknown setting")
        label, _, low, high = g.SETTINGS[k]
        if not low <= v <= high:
            raise HTTPException(422, f"{label}: enter a number from {low} to {high}")
        s.merge(m.Setting(key=k, value=str(v)))
    _remember_site(request, s)
    audit(s, user.username, "message", 0, "settings", after=body)
    s.commit()
    return {"ok": True}


class TextIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    subject: str = Field(min_length=2, max_length=200)
    body: str = Field(min_length=5, max_length=2500)


@router.put("/messages/texts/{key}")
def save_text(key: str, body: TextIn, user: m.User = Depends(ADMIN), s: Session = Depends(get_db)):
    if key not in g.TEXTS:
        raise HTTPException(404, "Unknown message")
    s.merge(m.MessageText(key=key, subject=body.subject, body=body.body))
    audit(s, user.username, "message", 0, "text_" + key)
    s.commit()
    return {"ok": True}


SAMPLE = {"name": "Sample Member", "number": "10245", "amount": "5.500", "details": "Membership: paid up to 31/10/2026, 2 months, BD 5.500", "paid up to": "31/10/2026", "receipt": "BKS-2026-000123",
          "link": "https://example.com", "books": "1. Sample Book (Book no. 12) - return by 31/12/2026", "date": "17/12/2026", "left": "No books are pending.", "code": "123456", "missing": "- WhatsApp number\n- Blood group"}


class Test(BaseModel):
    key: str
    to: str = Field(max_length=200, pattern=EMAIL)


@router.post("/messages/test")
def test(body: Test, tasks: BackgroundTasks, user: m.User = Depends(ADMIN), s: Session = Depends(get_db)):
    if body.key not in g.TEXTS:
        raise HTTPException(404, "Unknown message")
    if not mailer.ready():
        raise HTTPException(409, "Email is not set up yet. Add SMTP_USER and SMTP_PASSWORD in Render.")
    subject, text = g.write(s, body.key, SAMPLE)
    s.merge(m.Setting(key="msg_retry", value="0"))
    g.queue(s, "test", body.to, user.username, None, today(), "Test: " + subject[:190], text)
    s.commit()
    tasks.add_task(send_now)
    return {"ok": True}


# ---- reminders -----------------------------------------------------------
class Start(BaseModel):
    months: int = Field(1, ge=1, le=60)


@router.post("/messages/reminders")
def start(body: Start, request: Request, tasks: BackgroundTasks, user: m.User = Depends(SEND), s: Session = Depends(get_db)):
    wa = whatsapp.ready() and g.number(s, "msg_whatsapp_on") and g.number(s, "msg_wa_due")
    if not mailer.ready() and not wa:
        raise HTTPException(409, "Email is not set up yet. Ask the admin to add the BKS mail account in Render.")
    if not g.number(s, "msg_email_on") and not wa:
        raise HTTPException(409, "Email is switched off in the settings")
    if not g.number(s, "msg_due_on"):
        raise HTTPException(409, "Due reminders are switched off in the settings")
    _remember_site(request, s)
    n = g.start_reminders(s, today(), body.months, user.username)
    s.merge(m.Setting(key="msg_pause", value="0"))
    s.merge(m.Setting(key="msg_retry", value="0"))
    s.merge(m.Setting(key="wa_retry", value="0"))
    audit(s, user.username, "message", 0, "reminders", after={"members": n, "months": body.months})
    s.commit()
    tasks.add_task(send_now)
    return {"queued": n}


@router.post("/messages/profile")
def start_profile(tasks: BackgroundTasks, user: m.User = Depends(SEND), s: Session = Depends(get_db)):
    """Ask members to complete their details."""
    if not mailer.ready():
        raise HTTPException(409, "Email is not set up yet. Ask the admin to add the BKS mail account in Render.")
    if not g.number(s, "msg_email_on") or not g.number(s, "msg_profile_on"):
        raise HTTPException(409, "Profile update reminders are switched off in the settings")
    n = g.start_profile(s, today(), user.username)
    s.merge(m.Setting(key="msg_retry", value="0"))
    audit(s, user.username, "message", 0, "profile_reminders", after={"members": n})
    s.commit()
    tasks.add_task(send_now)
    return {"queued": n}


@router.post("/messages/reminders/{action}")
def control(action: Literal["pause", "continue", "stop"], user: m.User = Depends(SEND), s: Session = Depends(get_db)):
    if action == "stop":
        n = s.execute(update(m.Message).where(m.Message.kind.in_(("due", "profile")), m.Message.status == "queued").values(status="stopped")).rowcount
    else:
        n = 0
        s.merge(m.Setting(key="msg_pause", value="1" if action == "pause" else "0"))
    audit(s, user.username, "message", 0, action, after={"stopped": n} if n else None)
    s.commit()
    return {"stopped": n}


@router.get("/messages/log")
def log(status: str = "", kind: str = "", user: m.User = Depends(SEND), s: Session = Depends(get_db)):
    q = select(m.Message, m.Member.name, m.Member.member_number).outerjoin(m.Member, m.Member.id == m.Message.member_id).order_by(m.Message.id.desc()).limit(200)
    if status:
        q = q.where(m.Message.status == status)
    if kind:
        q = q.where(m.Message.kind == kind)
    return [{"id": x.id, "channel": x.channel, "kind": x.kind, "to": x.to, "name": name, "number": no, "status": x.status, "note": x.note, "created": x.created, "sent": x.sent_day,
             "by": x.created_by} for x, name, no in s.execute(q)]


@router.get("/messages/channels")
def channels(user: m.User = Depends(require_any("messages.send", "payments.receive", "desks.receive")), s: Session = Depends(get_db)):
    on = lambda c: bool(g.number(s, f"msg_{c}_on"))
    return {"email": on("email") and mailer.ready(), "whatsapp": on("whatsapp"), "whatsapp_api": whatsapp.ready(), "sms": on("sms") and g.sms_ready()}


# ---- one person ----------------------------------------------------------
class One(BaseModel):
    channel: Literal["email", "whatsapp", "sms"]
    to: str | None = Field(None, max_length=200)


def _deliver(s: Session, body: One, kind: str, email: str | None, mobile: str | None, member_id: int | None, subject: str, text: str, user: m.User, tasks: BackgroundTasks, values: dict) -> dict:
    """Email goes to the queue, SMS to the provider, and WhatsApp opens for the staff to press send."""
    day = today()
    if not g.number(s, f"msg_{body.channel}_on"):
        raise HTTPException(409, f"{body.channel.title()} is switched off in the settings")
    if body.channel == "email":
        to = (body.to or email or "").strip()
        if not g.re.fullmatch(EMAIL, to):
            raise HTTPException(422, "Write a correct email address")
        if not mailer.ready():
            raise HTTPException(409, "Email is not set up yet")
        g.queue(s, kind, to, user.username, member_id, day, subject, text)
        s.commit()
        tasks.add_task(send_now)
        return {"sent": to}
    to = g.phone(body.to or mobile)
    if to is None:
        raise HTTPException(422, "Write a correct mobile number with the country code")
    x = m.Message(channel=body.channel, kind=kind, to=to, member_id=member_id, body=text, status="sent", created=day, sent_day=day, created_by=user.username)
    if body.channel == "whatsapp":
        if g.sent_today(s, "whatsapp", day) >= g.number(s, "msg_whatsapp_limit"):
            raise HTTPException(409, "Today's WhatsApp limit is reached. This keeps the BKS number from being blocked.")
        if whatsapp.ready():
            g.queue_whatsapp(s, "due" if kind == "due_one" else kind, to, values, user.username, member_id, day, always=True)
            s.merge(m.Setting(key="wa_retry", value="0"))
            s.commit()
            tasks.add_task(send_now)
            return {"sent": to}
        s.add(x)
        s.commit()
        return {"open": g.whatsapp_link(to, text)}
    if not g.sms_ready():
        raise HTTPException(409, "SMS is not set up yet")
    try:
        g.send_sms(to, text)
    except Exception as e:
        g.logging.warning("SMS: %s", type(e).__name__)  # the address holds the provider's key, so it is not logged
        raise HTTPException(502, "The SMS provider did not accept the message")
    s.add(x)
    s.commit()
    return {"sent": to}


@router.post("/members/{member_number}/remind")
def remind(member_number: str, body: One, tasks: BackgroundTasks, user: m.User = Depends(require_any("messages.send", "payments.receive")), s: Session = Depends(get_db)):
    member = get_member(s, member_number)
    x = g.owing(s, today()).get(member_number)
    if x is None:
        raise HTTPException(409, "Nothing is due for this member")
    return _deliver(s, body, "due_one", member.email, member.whatsapp or member.mobile, member.id, *g.write(s, "due", g.due_values(member_number, x)), user, tasks, g.due_values(member_number, x))


def receipt_values(s: Session, p: m.Payment) -> tuple[dict, m.Member | None, m.Party | None]:
    member, party = s.get(m.Member, p.member_id) if p.member_id else None, s.get(m.Party, p.party_id) if p.party_id else None
    link = f"{g.site(s)}/static/receipt.html#no={p.receipt_no}&t={receipt_token(p.receipt_no)}"
    return {"name": member.name if member else p.payer_name or "", "number": member.member_number if member else "", "amount": f"{p.amount:.3f}", "receipt": p.receipt_no, "link": link}, member, party


@router.post("/receipts/{no}/send")
def send_receipt(no: str, body: One, request: Request, tasks: BackgroundTasks, user: m.User = Depends(require_any("payments.receive", "desks.receive")), s: Session = Depends(get_db)):
    p = s.scalar(select(m.Payment).where(m.Payment.receipt_no == no))
    if p is None:
        raise HTTPException(404, "Receipt not found")
    may_open(user, p)
    _remember_site(request, s)
    values, member, party = receipt_values(s, p)
    who = member or party
    return _deliver(s, body, "receipt", who.email if who else None, (member.whatsapp or member.mobile) if member else party.mobile if party else None, member.id if member else None,
                    *g.write(s, "receipt", values), user, tasks, values)


def after_payment(s: Session, p: m.Payment, request: Request, tasks: BackgroundTasks, who: str) -> str | None:
    """When the admin switched it on: the receipt goes by email, or by WhatsApp, without asking."""
    if whatsapp.ready() and g.number(s, "msg_wa_receipt") and p.member_id not in quiet(s, "whatsapp"):
        _remember_site(request, s)
        values, member, party = receipt_values(s, p)
        if g.queue_whatsapp(s, "receipt", (member.whatsapp or member.mobile) if member else party.mobile if party else None, values, who, member.id if member else None, today()):
            tasks.add_task(send_now)
        s.commit()
    if p.member_id in quiet(s, "email") or not (g.number(s, "msg_receipt_auto") and g.number(s, "msg_email_on") and mailer.ready()):
        return None
    _remember_site(request, s)
    values, member, party = receipt_values(s, p)
    to = ((member or party).email or "").strip() if member or party else ""
    if not g.re.fullmatch(EMAIL, to):
        return None
    g.queue(s, "receipt", to, who, member.id if member else None, today(), *g.write(s, "receipt", values))
    s.commit()
    tasks.add_task(send_now)
    return to


def after_join(s: Session, member: m.Member, request: Request, tasks: BackgroundTasks, who: str):
    if member.id not in quiet(s, "whatsapp") and g.queue_whatsapp(s, "welcome", member.whatsapp or member.mobile, {"name": member.name, "number": member.member_number}, who, member.id, today()):
        s.commit()
        tasks.add_task(send_now)
    if member.id not in quiet(s, "email") and g.number(s, "msg_welcome_auto") and g.number(s, "msg_email_on") and mailer.ready() and g.re.fullmatch(EMAIL, (member.email or "").strip()):
        _remember_site(request, s)
        g.queue(s, "welcome", member.email.strip(), who, member.id, today(), *g.write(s, "welcome", {"name": member.name, "number": member.member_number, "link": g.site(s) + "/app"}))
        s.commit()
        tasks.add_task(send_now)


# ---- problems from the app -----------------------------------------------
@router.get("/problems")
def problems(done: bool = False, user: m.User = Depends(require("problems.answer")), s: Session = Depends(get_db)):
    q = select(m.Problem, m.Member).join(m.Member, m.Member.id == m.Problem.member_id).where(m.Problem.answer.is_not(None) if done else m.Problem.answer.is_(None))
    return [{"id": p.id, "day": p.day, "text": p.text, "shown": p.shown, "answer": p.answer, "answered_by": p.answered_by, "name": x.name, "number": x.member_number, "mobile": x.mobile}
            for p, x in s.execute(q.order_by(m.Problem.id.desc()).limit(200))]


class Answer(BaseModel):
    answer: str = Field(min_length=2, max_length=1000)


@router.post("/problems/{problem_id}")
def answer(problem_id: int, body: Answer, user: m.User = Depends(require("problems.answer")), s: Session = Depends(get_db)):
    p = s.get(m.Problem, problem_id)
    if p is None:
        raise HTTPException(404, "Not found")
    p.answer, p.answered_by = body.answer.strip(), user.username
    audit(s, user.username, "problem", p.id, "answer")
    s.commit()
    return {"ok": True}
