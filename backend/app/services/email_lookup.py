"""Answer questions about the user's mail from their real inbox, never from a guess.

"Koi nayi mail hai kya?" must reach the inbox: when it doesn't, the reply has nothing
to go on and invents senders and subjects. So the question is recognised broadly here,
the inbox is synced first when it is not already fresh, and the reply gets every real
detail it could be asked about (sender and address, account, subject, when, a snippet),
so a follow-up ("kis company se?", "kya likha hai?") is answered from facts too.
"""

import asyncio
import logging
import re
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

# Mail the user just synced is fresh enough; past this Raghvi syncs before answering.
FRESH_FOR = timedelta(minutes=2)
# Raghvi won't keep the user waiting longer than this for a sync before answering.
SYNC_TIMEOUT_SECONDS = 12.0
SHOWN_EMAILS = 5
_SNIPPET_CHARS = 160

_MAIL = re.compile(r"\b(?:e-?mails?|mails?|inbox|gmail)\b", re.IGNORECASE)
_REPLY = re.compile(r"\b(?:reply|draft|jawab)\b", re.IGNORECASE)
# Writing or sending mail, or asking for someone's address, is not reading the inbox.
_NOT_A_CHECK = re.compile(
    r"\b(?:bhej\w*|send\w*|likh\w*|write|compose|forward\w*|mail\s*id|email\s*id|"
    r"e-?mail\s+address|mail\s+address|connect\w*|disconnect\w*|password|login|"
    r"sign\s*in|setting\w*)\b",
    re.IGNORECASE,
)
_UNREAD = re.compile(r"\b(?:unread|anread|bina\s+padh\w*|padhi\s+nahi|nahi\s+padh\w*)\b")
# "Rahul ka mail", "mail from Rahul", "Amazon se koi mail".
_SENDER_BEFORE = re.compile(
    r"\b([a-z0-9][\w.&-]*)\s+(?:ka|ki|ke|se|wala|wali|waali|waala)\s+(?:koi\s+)?"
    r"(?:(?:nayi|naya|naye|new|latest|last)\s+)?(?:e-?mails?|mails?)\b",
    re.IGNORECASE,
)
_SENDER_AFTER = re.compile(r"\b(?:e-?mails?|mails?)\s+from\s+([a-z0-9][\w.&-]*)", re.IGNORECASE)
_NOT_A_SENDER = {
    "koi",
    "kya",
    "meri",
    "mera",
    "mere",
    "my",
    "any",
    "new",
    "nayi",
    "naya",
    "naye",
    "aaj",
    "kal",
    "today",
    "yesterday",
    "abhi",
    "office",
    "work",
    "kaam",
    "personal",
    "college",
    "the",
    "a",
    "an",
    "ek",
    "is",
    "us",
    "iss",
    "uss",
    "sab",
    "saari",
    "saare",
    "all",
    "latest",
    "last",
    "unread",
    "important",
    "inbox",
    "gmail",
    "mail",
    "email",
    "kisi",
    "kis",
    "kaun",
    "kaunsi",
    "kaunsa",
    "your",
    "me",
    "you",
}


def is_mail_request(text: str) -> bool:
    """True when the text is about the user's mail at all (check or reply)."""
    from app.services.command_text import romanize_command

    lower = romanize_command(text or "").lower()
    return bool(_MAIL.search(lower)) and not _NOT_A_CHECK.search(lower)


def parse_email_intent(text: str) -> dict[str, Any] | None:
    """check_email / reply_email for a question about the user's mail, else None.

    Any question that mentions their mail counts ("koi nayi mail hai kya", "inbox mein
    kya hai", "Rahul ka mail aaya?"); sending mail or asking for an address does not.
    """
    from app.services.command_text import romanize_command

    text = romanize_command(text or "")
    if not is_mail_request(text):
        return None
    lower = text.lower()
    account_target = None
    if any(w in lower for w in ("work", "office", "kaam", "company")):
        account_target = "work"
    elif any(w in lower for w in ("personal", "private", "ghar")):
        account_target = "personal"
    elif any(w in lower for w in ("college", "university", "school")):
        account_target = "college"

    if _REPLY.search(lower):
        return {"type": "reply_email", "query": text, "account_label": account_target}
    return {
        "type": "check_email",
        "sender": _sender(text),
        "account_label": account_target,
        "unread_only": bool(_UNREAD.search(lower)),
    }


def _sender(text: str) -> str | None:
    for pattern in (_SENDER_AFTER, _SENDER_BEFORE):
        match = pattern.search(text)
        if match and match.group(1).lower() not in _NOT_A_SENDER:
            return match.group(1)
    return None


async def refresh_inbox(user_id: str, session: AsyncSession) -> bool:
    """Sync the user's email accounts unless they were synced in the last FRESH_FOR.

    Returns True when the stored mail is up to date, False when a sync failed or took
    too long (the reply must then say the list may not have the newest mail). Accounts
    waiting for a reconnect are not counted; see ``accounts_to_reconnect``. The sync
    runs in its own session, so a timeout never leaves the request's session half-used.
    """
    from app.db.session import async_session_maker
    from app.models.connected_account import ConnectedAccount
    from app.services.connected_account_service import ConnectedAccountService

    synced = (
        await session.scalars(
            select(ConnectedAccount.last_synced_at).where(
                and_(
                    ConnectedAccount.user_id == str(user_id),
                    ConnectedAccount.account_type == "email",
                    ConnectedAccount.is_active.is_(True),
                    ConnectedAccount.needs_reauth.is_(False),
                )
            )
        )
    ).all()
    if not synced:
        return True  # no account that can sync: the stored mail is all there is
    now = datetime.now(UTC).replace(tzinfo=None)
    if all(s is not None and now - s < FRESH_FOR for s in synced):
        return True

    async def _sync() -> bool:
        async with async_session_maker() as sync_session:
            results = await ConnectedAccountService.sync_all_accounts(
                user_id=str(user_id), session=sync_session
            )
        failed = [r for r in results if r.status == "error"]
        for r in failed:
            logger.warning(f"Inbox sync before answering failed for {r.account_label}")
        return not failed

    try:
        return await asyncio.wait_for(_sync(), timeout=SYNC_TIMEOUT_SECONDS)
    except TimeoutError:
        logger.warning("Inbox sync before answering timed out; answering from stored mail")
    except Exception:
        logger.exception("Inbox sync before answering failed; answering from stored mail")
    return False


async def accounts_to_reconnect(user_id: str, session: AsyncSession) -> list[str]:
    """Addresses whose mail has stopped arriving until the user reconnects them."""
    from app.models.connected_account import ConnectedAccount

    return list(
        (
            await session.scalars(
                select(ConnectedAccount.identifier).where(
                    and_(
                        ConnectedAccount.user_id == str(user_id),
                        ConnectedAccount.account_type == "email",
                        ConnectedAccount.is_active.is_(True),
                        ConnectedAccount.needs_reauth.is_(True),
                    )
                )
            )
        ).all()
    )


def _when(received_at: datetime | None, timezone: str, now: datetime) -> str:
    if received_at is None:
        return "time unknown"
    tz = ZoneInfo(timezone)
    local = received_at.replace(tzinfo=UTC).astimezone(tz)
    today = now.astimezone(tz).date()
    clock = local.strftime("%I:%M %p").lstrip("0")
    if local.date() == today:
        return f"today {clock}"
    if local.date() == today - timedelta(days=1):
        return f"yesterday {clock}"
    return local.strftime("%d %b %Y ") + clock


def _snippet(body: str | None) -> str:
    text = " ".join((body or "").split())
    return text if len(text) <= _SNIPPET_CHARS else text[:_SNIPPET_CHARS].rstrip() + "…"


def emails_context(
    emails: list[Any],
    *,
    fresh: bool,
    timezone: str,
    sender: str | None = None,
    account_label: str | None = None,
    unread_only: bool = False,
    latest: list[Any] | None = None,
    reconnect: list[str] | None = None,
    now: datetime | None = None,
) -> str:
    """The [EMAIL] block: every real detail of the mails found, or that there are none.

    ``latest`` is the newest mail without the filters, shown when the filtered search
    found nothing, so "nothing from X" never hides what is really in the inbox.
    """
    now = now or datetime.now(UTC)
    looked_for = []
    if sender:
        looked_for.append(f"from {sender}")
    if account_label:
        looked_for.append(f"in the {account_label} account")
    if unread_only:
        looked_for.append("unread only")
    scope = f" ({', '.join(looked_for)})" if looked_for else ""
    stale = (
        ""
        if fresh
        else (
            "The inbox could not be refreshed just now, so the newest mail may be missing: "
            "say so briefly.\n"
        )
    )
    if reconnect:
        stale += (
            f"Google has ended your access to {', '.join(reconnect)}, so new mail there is "
            "not reaching you. Tell the user warmly to reconnect it in Settings → Connected "
            "accounts, and never say there is no new mail in it.\n"
        )
    rules = (
        "These are the user's real emails. Mention only these: never add, rename or invent "
        "a sender, company, subject or detail. Only unread ones are new: never call a read "
        "email new. If they ask something these don't show, say "
        "you can't see it. If they say they can't find one in their inbox, believe them: say "
        "what you can see (sender, address, account, time) and never insist.\n"
        "Only bring these up if the user is asking about their mail."
    )
    if not emails:
        found = (
            f"[EMAIL: NOTHING FOUND{scope}]\n{stale}"
            "No matching email is in the user's inbox. Say that plainly. Do not make one up.\n"
        )
        if latest:
            found += (
                "The newest emails in the inbox, for anything else they ask:\n"
                + _describe(latest, timezone, now)
                + "\n"
            )
        return found + rules
    return (
        f"[EMAIL: {len(emails)} LATEST{scope}, newest first]\n{stale}"
        + _describe(emails, timezone, now)
        + "\n"
        + rules
    )


def _describe(emails: list[Any], timezone: str, now: datetime) -> str:
    lines = []
    for i, e in enumerate(emails, 1):
        name = e.sender_name or e.sender or "Unknown sender"
        address = f" <{e.sender}>" if e.sender and e.sender != name else ""
        account = e.account_label or "Mail"
        to = f" ({e.recipient})" if e.recipient else ""
        state = "read" if e.is_read else "unread"
        lines.append(
            f"{i}. From: {name}{address}\n"
            f"   Account: {account}{to} · {_when(e.received_at, timezone, now)} · {state}\n"
            f"   Subject: {e.subject or '(no subject)'}\n"
            f"   Says: {_snippet(e.body) or '(empty)'}"
        )
    return "\n".join(lines)


async def check_email_context(
    intent: dict[str, Any], user_id: str, session: AsyncSession, timezone: str
) -> str:
    """Sync if needed, then the [EMAIL] block for a check_email intent."""
    from app.services.communication_service import CommunicationService

    fresh = await refresh_inbox(user_id, session)
    reconnect = await accounts_to_reconnect(user_id, session)
    emails = await CommunicationService.get_emails(
        user_id=str(user_id),
        sender_query=intent.get("sender"),
        account_label_query=intent.get("account_label"),
        unread_only=intent.get("unread_only", False),
        limit=SHOWN_EMAILS,
        session=session,
    )
    filtered = intent.get("sender") or intent.get("account_label") or intent.get("unread_only")
    latest = None
    if not emails and filtered:
        latest = await CommunicationService.get_emails(
            user_id=str(user_id), limit=SHOWN_EMAILS, session=session
        )
    return emails_context(
        emails,
        fresh=fresh,
        timezone=timezone,
        sender=intent.get("sender"),
        account_label=intent.get("account_label"),
        unread_only=intent.get("unread_only", False),
        latest=latest,
        reconnect=reconnect,
    )


# A short follow-up about mail just shown: "kis company se?", "kya likha hai?",
# "mujhe nahi dikh rahi", "address kya hai".
_FOLLOW_UP_MAX_WORDS = 16
_FOLLOW_UP_LOOKBACK = 4


def email_question_before(earlier_messages: list[str]) -> str | None:
    """The user's email question this message follows up on, if any.

    ``earlier_messages`` are the user's previous messages in the follow-up window,
    newest first. Walking back over short follow-ups, the first email question found is
    returned; any other command, or a long message, means the topic changed.
    """
    from app.services.command_text import _is_command

    for earlier in earlier_messages[:_FOLLOW_UP_LOOKBACK]:
        intent = parse_email_intent(earlier)
        if intent and intent["type"] == "check_email":
            return earlier
        if len(earlier.split()) > _FOLLOW_UP_MAX_WORDS or _is_command(earlier):
            return None
    return None


def is_short_follow_up(message: str) -> bool:
    return 0 < len((message or "").split()) <= _FOLLOW_UP_MAX_WORDS
