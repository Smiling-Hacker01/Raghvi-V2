"""GET /calendar/events: the Today screen always learns why a calendar is empty."""

from datetime import datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

from httpx import AsyncClient

from app.services import calendar_service as cal


def _event(title: str, start: datetime) -> cal.CalendarEvent:
    return cal.CalendarEvent(
        id=title.lower(),
        title=title,
        start=start,
        end=start + timedelta(hours=1),
        attendees=["a@example.com"],
        meet_link="https://meet.google.com/abc-defg-hij",
    )


async def test_requires_sign_in(client: AsyncClient):
    assert (await client.get("/calendar/events")).status_code == 401


async def test_not_connected_is_reported(client: AsyncClient, auth_headers: dict):
    with patch.object(cal, "google_access", AsyncMock(return_value=(None, None))):
        resp = await client.get("/calendar/events", headers=auth_headers)
    body = resp.json()
    assert resp.status_code == 200
    assert body["status"] == "not_connected" and body["events"] == []
    assert "Connect your Google account" in body["detail"]


async def test_events_for_today_in_the_users_timezone(client: AsyncClient, auth_headers: dict):
    await client.patch("/auth/me", headers=auth_headers, json={"timezone": "Europe/Berlin"})
    listing = AsyncMock(return_value=[_event("Standup", datetime.now().astimezone())])
    with (
        patch.object(cal, "google_access", AsyncMock(return_value=(MagicMock(), "tok"))),
        patch.object(cal, "list_upcoming", listing),
    ):
        resp = await client.get("/calendar/events?days=2", headers=auth_headers)
    body = resp.json()
    assert body["status"] == "ok" and body["timezone"] == "Europe/Berlin"
    assert body["events"][0]["title"] == "Standup"
    _token, start, end = listing.await_args.args[:3]
    assert (start.hour, start.minute, str(start.tzinfo)) == (0, 0, "Europe/Berlin")
    assert end - start == timedelta(days=2)


async def test_google_refusal_and_outage_are_told_apart(client: AsyncClient, auth_headers: dict):
    access = patch.object(cal, "google_access", AsyncMock(return_value=(MagicMock(), "tok")))
    for error, status in (
        (cal.CalendarError("refused", needs_reauth=True), "needs_reauth"),
        (cal.CalendarError("Couldn't reach Google Calendar"), "unavailable"),
    ):
        with access, patch.object(cal, "list_upcoming", AsyncMock(side_effect=error)):
            body = (await client.get("/calendar/events", headers=auth_headers)).json()
        assert body["status"] == status and body["events"] == []


async def test_days_is_bounded(client: AsyncClient, auth_headers: dict):
    assert (await client.get("/calendar/events?days=0", headers=auth_headers)).status_code == 422
    assert (await client.get("/calendar/events?days=99", headers=auth_headers)).status_code == 422
