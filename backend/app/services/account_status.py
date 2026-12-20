"""Whether the accounts a request depends on are connected, and what Raghvi says if not.

Reading email needs a connected email account; meetings, calendar events and calendar
changes need a Google account with calendar access. Without one, Raghvi must tell the
user to connect it in Settings first, never guess an answer ("no new emails", "your
meeting is set") from data she does not have.

These checks read the database only; they make no network calls.
"""

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession


def not_connected_context(
    *,
    service: str,
    what_it_needs: str,
    where: str,
    cannot: str,
    example: str,
    asked: str | None = None,
) -> str:
    """Prompt context for a request that needs an integration the user hasn't connected.

    The reply must sound like a friend, not an error: warm, in the user's language,
    clear that this can't be done until it is connected, exactly where to do it, and
    that Raghvi will do it as soon as they have.
    """
    asked_line = f"The user asked for: {asked}.\n" if asked else ""
    return (
        f"[{service}: NOT CONNECTED]\n"
        f"{asked_line}"
        f"You can't {cannot} until the user connects {what_it_needs} ({where}). Nothing has "
        "been done.\n"
        "Say this like a close friend would, warmly and in their language, never like an "
        "error message: you'd love to help, you can't do it until they connect it, tell "
        "them exactly where, and that you'll do it right away once they have. For example: "
        f'"{example}"\n'
        "Until then do not guess, do not describe or invent anything, do not ask for other "
        "details, and do not say it is done."
    )


EMAIL_NOT_CONNECTED = not_connected_context(
    service="EMAIL",
    what_it_needs="their Gmail or other email account",
    where="Settings → Connected accounts",
    cannot="read, check or reply to their emails",
    example=(
        "Yaar, jab tak tum apna Gmail connect nahi karte, main tumhare mails nahi dekh "
        "paungi. Bas ek baar Settings → Connected accounts mein connect kar do, phir bolna, "
        "main turant check kar dungi."
    ),
)

WHATSAPP_NOT_CONNECTED = not_connected_context(
    service="WHATSAPP",
    what_it_needs="WhatsApp notification access",
    where="Settings → Permissions → WhatsApp notification access",
    cannot="see or read their WhatsApp messages",
    example=(
        "Arre, jab tak tum WhatsApp notification access on nahi karte, main tumhare "
        "messages nahi padh sakti. Settings → Permissions mein jaake ek baar on kar do, "
        "phir jo bhi message aayega main bata dungi."
    ),
)

COMMUNICATION_LOOKUP_FAILED = (
    "[COMMUNICATION STATUS: LOOKUP FAILED] Something went wrong while checking this just "
    "now. Tell the user kindly that you couldn't check it right now and to try again in a "
    "moment. Do not guess, and do not say anything was found, scheduled or sent."
)


def calendar_not_connected_context(what: str | None = None) -> str:
    """Prompt context when a request needs Google Calendar and none is connected."""
    return not_connected_context(
        service="CALENDAR",
        what_it_needs="their Google account with calendar access",
        where="Settings → Connected accounts",
        cannot="see their calendar, schedule meetings or add events",
        example=(
            "Yaar, jab tak tum apna Google account connect nahi karte, main tumhare "
            "calendar mein kuch add nahi kar sakti. Settings → Connected accounts mein "
            "ek baar connect kar do, phir bolna, main turant set kar dungi."
        ),
        asked=what,
    )


async def _active_accounts(user_id: str, session: AsyncSession, **match: str) -> list:
    from app.models.connected_account import ConnectedAccount

    conditions = [
        ConnectedAccount.user_id == str(user_id),
        ConnectedAccount.is_active.is_(True),
    ]
    conditions += [getattr(ConnectedAccount, k) == v for k, v in match.items()]
    return list((await session.scalars(select(ConnectedAccount).where(and_(*conditions)))).all())


async def has_email_account(user_id: str, session: AsyncSession) -> bool:
    """Whether any email account (Gmail sign-in or IMAP) is connected and active."""
    return bool(await _active_accounts(user_id, session, account_type="email"))


async def has_google_calendar(user_id: str, session: AsyncSession) -> bool:
    """Whether a Google account that can reach Google Calendar is connected and active."""
    from app.services.connected_account_service import ConnectedAccountService

    for account in await _active_accounts(user_id, session, provider="gmail"):
        creds = ConnectedAccountService.decrypt_credentials(
            str(user_id), account.encrypted_credentials or ""
        )
        if creds.get("refresh_token") or creds.get("auth_type") == "oauth2":
            return True
    return False


async def has_captured_whatsapp(user_id: str, session: AsyncSession) -> bool:
    """Whether the phone has ever passed on a WhatsApp message for this user."""
    from app.models.communication import CommunicationItem

    found = await session.scalar(
        select(CommunicationItem.id)
        .where(
            CommunicationItem.user_id == str(user_id),
            CommunicationItem.channel == "whatsapp",
        )
        .limit(1)
    )
    return found is not None


# An older app doesn't report notification access; if no WhatsApp message has ever
# arrived, access is probably off, but that is not certain, so the reply says "probably".
WHATSAPP_NOTHING_SEEN = (
    "[WHATSAPP: NOTHING RECEIVED YET]\n"
    "No WhatsApp message has ever reached you from the user's phone, so WhatsApp "
    "notification access is probably off. Nothing has been read.\n"
    "Tell them warmly, like a friend: you can't see their WhatsApp messages yet; if they "
    "turn on Settings → Permissions → WhatsApp notification access, you'll be able to tell "
    "them about new messages. Do not guess or invent any message."
)


async def whatsapp_reading_context(user_id: str, session: AsyncSession) -> str | None:
    """Why WhatsApp messages can't be read right now, or None if they can."""
    from app.core.device_access import device_allows

    allowed = device_allows("whatsapp_notifications")
    if allowed is False:
        return WHATSAPP_NOT_CONNECTED
    if allowed is None and not await has_captured_whatsapp(user_id, session):
        return WHATSAPP_NOTHING_SEEN
    return None
