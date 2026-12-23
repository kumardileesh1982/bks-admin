"""Sends email through the BKS mail account (SMTP_USER and SMTP_PASSWORD in the Render environment)."""
import logging
import os
import smtplib
import ssl
from email.message import EmailMessage


def ready() -> bool:
    return bool(os.getenv("SMTP_USER") and os.getenv("SMTP_PASSWORD"))


class Post:
    """One connection for several messages. Raises when a message cannot be sent."""

    def __enter__(self):
        self.server = smtplib.SMTP_SSL(os.getenv("SMTP_HOST", "smtp.gmail.com"), int(os.getenv("SMTP_PORT", "465")), timeout=20, context=ssl.create_default_context())
        self.server.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
        return self

    def __exit__(self, *_):
        try:
            self.server.quit()
        except smtplib.SMTPException:
            pass

    def send(self, to: str, subject: str, text: str):
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = os.environ["SMTP_USER"], to, " ".join(subject.split())
        msg.set_content(text)
        self.server.send_message(msg)


def send(to: str, subject: str, text: str):
    """One message, for login codes and library receipts. A problem is written to the log only."""
    if not ready():
        logging.warning("Email is not set up; nothing sent")
        return
    try:
        with Post() as post:
            post.send(to, subject, text)
    except Exception:
        logging.exception("Could not send an email")
