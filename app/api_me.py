"""Member login by registered email (one-time code) and the member's own page."""
import hashlib
import hmac
import logging
import os
import secrets
import smtplib
import time
from email.message import EmailMessage

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import models as m
from .api_family import cards_link
from .api_members import get_member, today
from .api_receipts import token as receipt_token
from .auth import require
from .deps import get_db
from .security import _secret
from .services import apply_expired_holds, audit, outstanding, paid_up_to

router = APIRouter()
CODE_SECONDS, SESSION_SECONDS, MAX_TRIES = 600, 30 * 86400, 5


def _hash(text: str) -> str:
    return hmac.new(_secret().encode(), f"member:{text}".encode(), hashlib.sha256).hexdigest()


def send_mail(to: str, code: str):
    user, password = os.getenv("SMTP_USER"), os.getenv("SMTP_PASSWORD")
    if not (user and password):
        logging.warning("Email is not set up; login code not sent")
        return
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = user, to, "BKS member login code"
    msg.set_content(f"Your BKS login code is {code}. It works for 10 minutes. Do not share it.")
    try:
        with smtplib.SMTP_SSL(os.getenv("SMTP_HOST", "smtp.gmail.com"), int(os.getenv("SMTP_PORT", "465")), timeout=20) as server:
            server.login(user, password)
            server.send_message(msg)
    except Exception:
        logging.exception("Could not send the login code")


def _by_email(s: Session, email: str) -> m.Member | None:
    found = s.scalars(select(m.Member).where(func.lower(m.Member.email) == email.strip().lower(),
                                             m.Member.status == "active")).all()
    return found[0] if len(found) == 1 else None


def _new_code(s: Session, member: m.Member) -> str:
    code, now = f"{secrets.randbelow(10 ** 6):06d}", int(time.time())
    s.merge(m.MemberLogin(member_id=member.id, code_hash=_hash(code), expires=now + CODE_SECONDS, sent_at=now, tries=0))
    return code


class Email(BaseModel):
    email: str = Field(max_length=200)


class Login(Email):
    code: str = Field(max_length=10)


@router.post("/member-app/request")
def request_code(body: Email, tasks: BackgroundTasks, s: Session = Depends(get_db)):
    if apply_expired_holds(s, today()):
        s.commit()
    member = _by_email(s, body.email)
    if member:
        row = s.get(m.MemberLogin, member.id)
        if row is None or time.time() - row.sent_at >= 60:
            tasks.add_task(send_mail, member.email, _new_code(s, member))
            s.commit()
    return {"message": "If this email is registered, a code has been sent."}  # same answer either way


@router.post("/member-app/verify")
def verify(body: Login, s: Session = Depends(get_db)):
    member = _by_email(s, body.email)
    row = member and s.get(m.MemberLogin, member.id)
    if not row or row.expires < time.time() or row.tries >= MAX_TRIES:
        raise HTTPException(401, "Wrong or expired code")
    if not hmac.compare_digest(row.code_hash, _hash(body.code.strip())):
        row.tries += 1
        s.commit()
        raise HTTPException(401, "Wrong or expired code")
    row.expires = 0  # used once
    s.commit()
    body_ = f"{member.id}.{int(time.time()) + SESSION_SECONDS}"
    return {"token": f"{body_}.{_hash(body_)}"}


@router.post("/members/{member_number}/login-code")
def office_code(member_number: str, user: m.User = Depends(require("members.edit")), s: Session = Depends(get_db)):
    """The office can read a code to a member who is at the desk or has no email access."""
    member = get_member(s, member_number)
    if member.status != "active" or not member.email or _by_email(s, member.email) is None:
        raise HTTPException(409, "Needs an active member with an email that no other active member uses")
    code = _new_code(s, member)
    audit(s, user.username, "member", member.id, "login_code")
    s.commit()
    return {"code": code, "email": member.email}


@router.get("/member-app/me")
def me(authorization: str = Header(""), s: Session = Depends(get_db)):
    try:
        member_id, expires, sig = authorization.removeprefix("Bearer ").split(".")
        ok = hmac.compare_digest(sig, _hash(f"{member_id}.{expires}")) and int(expires) > time.time()
    except ValueError:
        ok = False
    member = s.get(m.Member, int(member_id)) if ok else None
    if member is None or member.status != "active":
        raise HTTPException(401, "Please sign in again")
    dues = outstanding(s, member, today())
    subs = [{"name": x.label, "paid_up_to": paid_up_to(x), "due": str(dues["by_subscription"][x.key])} for x in member.subscriptions]
    receipts = [{"no": p.receipt_no, "date": p.paid_on, "amount": f"{p.amount:.3f}",
                 "url": f"/static/receipt.html#no={p.receipt_no}&t={receipt_token(p.receipt_no)}"}
                for p in s.scalars(select(m.Payment).where(m.Payment.member_id == member.id).order_by(m.Payment.id.desc()).limit(20))]
    cards = cards_link(member.member_number, m.User(username="member-app"), s)["url"]
    s.commit()
    return {"name": member.name, "member_number": member.member_number, "total_due": str(dues["total"]),
            "subscriptions": subs, "receipts": receipts, "cards": cards}
