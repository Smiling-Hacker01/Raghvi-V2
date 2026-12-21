"""Read and change the user's Google Calendar events.

Google Calendar is the source of truth: Raghvi never keeps her own copy of an event.
Every change is sent with ``sendUpdates=all`` (Google emails the attendees) and is
reported as done only when Google's response shows it.
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from urllib.parse import quote
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import aiohttp
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

EVENTS_URL = "https://www.googleapis.com/calendar/v3/calendars/primary/events"


class CalendarError(Exception):
    """A calendar operation failed; ``needs_reauth`` when Google refused our access."""

    def __init__(self, message: str, needs_reauth: bool = False):
        super().__init__(message)
        self.needs_reauth = needs_reauth


@dataclass
class CalendarEvent:
    id: str
    title: str
    start: datetime
    end: datetime
    attendees: list[str] = field(default_factory=list)
    html_link: str | None = None
    meet_link: str | None = None

    @classmethod
    def from_google(cls, data: dict[str, Any]) -> "CalendarEvent | None":
        start = (data.get("start") or {}).get("dateTime")
        end = (data.get("end") or {}).get("dateTime")
        if not start or not end:
            return None  # all-day events have no time to reschedule around
        return cls(
            id=data["id"],
            title=data.get("summary") or "(no title)",
            start=datetime.fromisoformat(start),
            end=datetime.fromisoformat(end),
            attendees=[
                a["email"]
                for a in data.get("attendees", [])
                if a.get("email") and not a.get("self") and not a.get("resource")
            ],
            html_link=data.get("htmlLink"),
            meet_link=data.get("hangoutLink"),
        )


def user_timezone(user: Any) -> str:
    """The user's IANA timezone (set from their phone), else the server default."""
    from app.core.config import get_settings

    name = ((getattr(user, "preferences", None) or {}).get("timezone") or "").strip()
    if name:
        try:
            ZoneInfo(name)
            return name
        except (ZoneInfoNotFoundError, ValueError):
            logger.warning(f"Ignoring invalid timezone preference {name!r}")
    return get_settings().meeting_timezone


async def timezone_for(user_id: str, session: AsyncSession) -> str:
    """user_timezone() for a user known only by id."""
    from app.models.user import User

    return user_timezone(await session.get(User, str(user_id)))


async def google_access(user_id: str, session: AsyncSession) -> tuple[Any, str | None]:
    """The user's Google (Gmail OAuth) account and a fresh access token, or (None, None).

    A working account is preferred. If every one needs reconnecting, the first is returned
    with its last token, which Google refuses, so callers ask the user to reconnect.
    """
    from app.models.connected_account import ConnectedAccount
    from app.services.connected_account_service import ConnectedAccountService
    from app.services.google_oauth_service import GoogleAccessRevokedError, GoogleOAuthService

    revoked: tuple[Any, str | None] = (None, None)
    accounts = (
        await session.scalars(
            select(ConnectedAccount).where(
                and_(
                    ConnectedAccount.user_id == str(user_id),
                    ConnectedAccount.provider == "gmail",
                    ConnectedAccount.is_active.is_(True),
                )
            )
        )
    ).all()
    for account in accounts:
        creds = ConnectedAccountService.decrypt_credentials(
            str(user_id), account.encrypted_credentials or ""
        )
        if not (creds.get("refresh_token") or creds.get("auth_type") == "oauth2"):
            continue
        token = creds.get("access_token")
        if account.needs_reauth:
            revoked = revoked if revoked[0] else (account, token)
            continue
        if creds.get("refresh_token"):
            try:
                token = await GoogleOAuthService.refresh_access_token(creds["refresh_token"])
                creds["access_token"] = token
                account.encrypted_credentials = ConnectedAccountService.encrypt_credentials(
                    str(user_id), creds
                )
                await session.commit()
            except GoogleAccessRevokedError:
                await ConnectedAccountService.mark_needs_reauth(account, session)
                revoked = revoked if revoked[0] else (account, token)
                continue
            except Exception as err:
                logger.warning(f"Could not refresh Google OAuth token: {err}")
        return account, token
    return revoked


async def _request(method: str, url: str, token: str, json: dict | None = None) -> dict | None:
    """Call the Calendar API; raise CalendarError with a user-safe message on failure."""
    try:
        async with (
            aiohttp.ClientSession() as client,
            client.request(
                method,
                url,
                headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                json=json,
            ) as resp,
        ):
            if resp.status == 204:
                return None
            if resp.status in (200, 201):
                return await resp.json()
            body = await resp.text()
            logger.warning(f"Calendar API {method} returned {resp.status}: {body[:300]}")
            if resp.status in (401, 403):
                raise CalendarError("Google Calendar access was refused", needs_reauth=True)
            if resp.status in (404, 410):
                raise CalendarError("That event no longer exists in your calendar")
            raise CalendarError(f"Google Calendar returned an error ({resp.status})")
    except CalendarError:
        raise
    except Exception as e:
        logger.warning(f"Calendar API {method} failed: {e}")
        raise CalendarError("Couldn't reach Google Calendar") from e


async def list_upcoming(
    token: str, time_min: datetime, time_max: datetime, query: str | None = None, limit: int = 15
) -> list[CalendarEvent]:
    url = (
        f"{EVENTS_URL}?singleEvents=true&orderBy=startTime&maxResults={limit}"
        f"&timeMin={quote(time_min.isoformat())}&timeMax={quote(time_max.isoformat())}"
    )
    if query:
        url += f"&q={quote(query)}"
    data = await _request("GET", url, token) or {}
    events = [CalendarEvent.from_google(item) for item in data.get("items", [])]
    return [e for e in events if e is not None]


async def get_event(token: str, event_id: str) -> CalendarEvent:
    data = await _request("GET", f"{EVENTS_URL}/{quote(event_id)}", token)
    event = CalendarEvent.from_google(data or {})
    if event is None:
        raise CalendarError("That event has no start time to change")
    return event


async def reschedule(token: str, event_id: str, new_start: datetime, tz_name: str) -> CalendarEvent:
    """Move an event, keeping its length. Verified against Google's response."""
    current = await get_event(token, event_id)
    new_end = new_start + (current.end - current.start)
    data = await _request(
        "PATCH",
        f"{EVENTS_URL}/{quote(event_id)}?sendUpdates=all",
        token,
        {
            "start": {"dateTime": new_start.isoformat(), "timeZone": tz_name},
            "end": {"dateTime": new_end.isoformat(), "timeZone": tz_name},
        },
    )
    updated = CalendarEvent.from_google(data or {})
    if updated is None or abs((updated.start - new_start).total_seconds()) >= 60:
        raise CalendarError("Google Calendar didn't apply the new time")
    return updated


async def cancel(token: str, event_id: str) -> None:
    """Delete the event; Google emails the attendees the cancellation."""
    await _request("DELETE", f"{EVENTS_URL}/{quote(event_id)}?sendUpdates=all", token)


async def change_attendees(
    token: str, event_id: str, add: list[str], remove: list[str]
) -> tuple[CalendarEvent, list[str], list[str]]:
    """Add/remove attendees. Returns the event and the emails actually added/removed.

    Raises CalendarError if Google's reply shows a requested change did not happen; a
    person already invited (or already absent) is simply not listed as changed.
    """
    raw = await _request("GET", f"{EVENTS_URL}/{quote(event_id)}", token) or {}
    attendees = list(raw.get("attendees", []))
    present = {(a.get("email") or "").lower() for a in attendees}
    drop = {e.lower() for e in remove}
    kept = [a for a in attendees if (a.get("email") or "").lower() not in drop]
    kept += [{"email": e} for e in add if e.lower() not in present]
    data = await _request(
        "PATCH",
        f"{EVENTS_URL}/{quote(event_id)}?sendUpdates=all",
        token,
        {"attendees": kept},
    )
    updated = CalendarEvent.from_google(data or {})
    if updated is None:
        raise CalendarError("Google Calendar didn't return the updated event")
    now = {e.lower() for e in updated.attendees}
    added = [e for e in add if e.lower() in now and e.lower() not in present]
    removed = [e for e in remove if e.lower() in present and e.lower() not in now]
    missing = [e for e in add if e.lower() not in now] + [e for e in remove if e.lower() in now]
    if missing:
        raise CalendarError(f"Google Calendar didn't apply the change for {', '.join(missing)}")
    return updated, added, removed
