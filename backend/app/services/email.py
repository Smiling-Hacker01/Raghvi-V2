"""Transactional email sender for account emails (e.g. password reset).

Delivery order:
1. Brevo HTTP API (port 443) — works on hosts that block outbound SMTP, such as
   Render's free tier, which blocks ports 25/465/587.
2. SMTP over SSL — for local dev or paid hosts where SMTP is allowed.

Both paths are time-boxed so a blocked port or slow server can never hang the caller,
and every failure is swallowed to a boolean so SMTP/API internals never reach the user.
"""

import asyncio
import logging
from email.mime.text import MIMEText

import httpx

from app.core.config import get_settings

logger = logging.getLogger(__name__)

_HTTP_TIMEOUT = 15.0
_SMTP_TIMEOUT = 15.0


async def send_email(recipient: str, subject: str, body: str) -> bool:
    """Send a plain-text email. Returns True on success, False otherwise."""
    settings = get_settings()

    # Prefer Brevo; fall through to SMTP only if Brevo is unconfigured or fails.
    if settings.brevo_api_key and await _send_via_brevo(settings, recipient, subject, body):
        return True

    if settings.email_user and settings.email_password:
        return await asyncio.to_thread(_send_via_smtp, settings, recipient, subject, body)

    logger.warning("No email provider configured; cannot send '%s' to %s", subject, recipient)
    return False


def _from_address(settings) -> str:
    return settings.email_from or settings.email_user or "no-reply@raghvi.app"


async def _send_via_brevo(settings, recipient: str, subject: str, body: str) -> bool:
    try:
        async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as client:
            resp = await client.post(
                "https://api.brevo.com/v3/smtp/email",
                headers={
                    "api-key": settings.brevo_api_key,
                    "accept": "application/json",
                    "content-type": "application/json",
                },
                json={
                    "sender": {"email": _from_address(settings), "name": settings.email_from_name},
                    "to": [{"email": recipient}],
                    "subject": subject,
                    "textContent": body,
                },
            )
        if resp.status_code in (200, 201, 202):
            logger.info("Sent '%s' email to %s via Brevo", subject, recipient)
            return True
        logger.error("Brevo send failed (%s): %s", resp.status_code, resp.text[:200])
        return False
    except Exception as e:
        logger.error("Brevo send error for '%s': %s", subject, e)
        return False


def _send_via_smtp(settings, recipient: str, subject: str, body: str) -> bool:
    import smtplib

    try:
        msg = MIMEText(body, "plain", "utf-8")
        msg["Subject"] = subject
        msg["From"] = _from_address(settings)
        msg["To"] = recipient

        with smtplib.SMTP_SSL(
            settings.email_smtp_host, settings.email_smtp_port, timeout=_SMTP_TIMEOUT
        ) as server:
            server.login(settings.email_user, settings.email_password)
            server.send_message(msg)
        logger.info("Sent '%s' email to %s via SMTP", subject, recipient)
        return True
    except Exception as e:
        logger.error("SMTP send error for '%s': %s", subject, e)
        return False


def is_email_configured() -> bool:
    settings = get_settings()
    return bool(settings.brevo_api_key or (settings.email_user and settings.email_password))
