"""Minimal transactional email sender used for account emails (e.g. password reset).

Uses the same SMTP-over-SSL credentials as the rest of the app. Sending is run in a
worker thread so it never blocks the async event loop, and failures are swallowed to a
boolean so callers can decide how to respond without leaking SMTP internals to users.
"""

import asyncio
import logging
from email.mime.text import MIMEText

from app.core.config import get_settings

logger = logging.getLogger(__name__)


def _send_sync(recipient: str, subject: str, body: str) -> bool:
    import smtplib

    settings = get_settings()
    host = settings.email_smtp_host
    port = settings.email_smtp_port
    user = settings.email_user
    password = settings.email_password

    if not user or not password:
        logger.warning("SMTP credentials not configured; cannot send '%s' email", subject)
        return False

    try:
        msg = MIMEText(body, "plain", "utf-8")
        msg["Subject"] = subject
        msg["From"] = user
        msg["To"] = recipient

        with smtplib.SMTP_SSL(host, port) as server:
            server.login(user, password)
            server.send_message(msg)
        logger.info("Sent '%s' email to %s", subject, recipient)
        return True
    except Exception as e:
        logger.error("Failed to send '%s' email: %s", subject, e)
        return False


async def send_email(recipient: str, subject: str, body: str) -> bool:
    """Send a plain-text email. Returns True on success, False otherwise."""
    return await asyncio.to_thread(_send_sync, recipient, subject, body)


def is_email_configured() -> bool:
    settings = get_settings()
    return bool(settings.email_user and settings.email_password)
