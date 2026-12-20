"""Calendar events for the app's Today screen.

Always says *why* there are no events: the user has none, no Google account is connected,
Google refused access, or Google couldn't be reached. An empty list never stands in for
"we couldn't look".
"""

import logging
from datetime import datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel

from app.middleware.auth import CurrentUser, DbSession
from app.services import calendar_service as cal
from app.services.meeting_time import get_timezone
from app.services.subscription_service import SubscriptionService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/calendar", tags=["calendar"])


class CalendarEventItem(BaseModel):
    id: str
    title: str
    start: str
    end: str
    attendees: list[str]
    meet_link: str | None = None
    html_link: str | None = None


class CalendarEventsResponse(BaseModel):
    status: Literal["ok", "premium_required", "not_connected", "needs_reauth", "unavailable"]
    timezone: str
    events: list[CalendarEventItem] = []
    detail: str | None = None


@router.get("/events", response_model=CalendarEventsResponse)
async def list_events(
    current_user: CurrentUser,
    session: DbSession,
    days: int = Query(default=1, ge=1, le=14),
) -> CalendarEventsResponse:
    """Timed events from the start of today (user's timezone) for ``days`` days."""
    tz_name = cal.user_timezone(current_user)
    tz = get_timezone(tz_name)
    start = datetime.combine(datetime.now(tz).date(), datetime.min.time(), tzinfo=tz)
    end = start + timedelta(days=days)

    # Calendar is premium. Said as a status, not an error, so the Today screen can explain it.
    if not await SubscriptionService.has_premium_access(current_user, session):
        return CalendarEventsResponse(
            status="premium_required",
            timezone=tz_name,
            detail="Your calendar is part of Premium. Your free trial has ended.",
        )

    _account, token = await cal.google_access(str(current_user.id), session)
    if not token:
        return CalendarEventsResponse(
            status="not_connected",
            timezone=tz_name,
            detail="Connect your Google account to see your calendar.",
        )
    try:
        events = await cal.list_upcoming(token, start, end, limit=50)
    except cal.CalendarError as e:
        return CalendarEventsResponse(
            status="needs_reauth" if e.needs_reauth else "unavailable",
            timezone=tz_name,
            detail=f"{e}." + (" Reconnect your Google account." if e.needs_reauth else ""),
        )
    return CalendarEventsResponse(
        status="ok",
        timezone=tz_name,
        events=[
            CalendarEventItem(
                id=e.id,
                title=e.title,
                start=e.start.isoformat(),
                end=e.end.isoformat(),
                attendees=e.attendees,
                meet_link=e.meet_link,
                html_link=e.html_link,
            )
            for e in events
        ],
    )
