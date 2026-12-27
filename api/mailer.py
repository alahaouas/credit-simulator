"""Plain-text emails through SMTP, with the same settings as the sign-in links."""
from __future__ import annotations

import os
import smtplib
import ssl
from email.message import EmailMessage

_TIMEOUT_SECONDS = 15
_SETTINGS = ("SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD", "EMAIL_FROM")


def is_configured() -> bool:
    return all(os.environ.get(name, "").strip() for name in _SETTINGS)


def send_email(to: str, subject: str, text: str) -> None:
    """Send one email, always over an encrypted connection. Raises on failure."""
    host, user, password, sender = (os.environ[name].strip() for name in _SETTINGS)
    port = int(os.environ.get("SMTP_PORT", "").strip() or 465)
    message = EmailMessage()
    message["From"], message["To"], message["Subject"] = sender, to, subject
    message.set_content(text)
    context = ssl.create_default_context()
    if port == 465:
        connection = smtplib.SMTP_SSL(host, port, timeout=_TIMEOUT_SECONDS, context=context)
    else:
        connection = smtplib.SMTP(host, port, timeout=_TIMEOUT_SECONDS)
    with connection as smtp:
        if port != 465:
            smtp.starttls(context=context)
        smtp.login(user, password)
        smtp.send_message(message)
