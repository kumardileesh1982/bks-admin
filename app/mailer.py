"""Sends one email through the BKS mail account (SMTP_USER and SMTP_PASSWORD in the Render environment)."""
import logging
import os
import smtplib
from email.message import EmailMessage


def ready() -> bool:
    return bool(os.getenv("SMTP_USER") and os.getenv("SMTP_PASSWORD"))


def send(to: str, subject: str, text: str):
    if not ready():
        logging.warning("Email is not set up; nothing sent")
        return
    user = os.environ["SMTP_USER"]
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = user, to, subject
    msg.set_content(text)
    try:
        with smtplib.SMTP_SSL(os.getenv("SMTP_HOST", "smtp.gmail.com"), int(os.getenv("SMTP_PORT", "465")), timeout=20) as server:
            server.login(user, os.environ["SMTP_PASSWORD"])
            server.send_message(msg)
    except Exception:
        logging.exception("Could not send an email")
