"""Calendar is premium: once the trial ends, Raghvi says so instead of reading or changing
the calendar. Viewing and disconnecting connected accounts stays free, so a user can always
remove their Google access."""

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import AsyncClient

from app.services import calendar_service as cal
from app.services.action_service import ActionService
from app.services.calendar_commands import (
    CALENDAR_PREMIUM_REQUIRED,
    parse_calendar_command,
    resolve_calendar_command,
)
from app.services.subscription_service import SubscriptionService

pytestmark = pytest.mark.asyncio


@pytest.fixture
def trial_over(monkeypatch):
    async def _no(*args, **kwargs):
        return False

    monkeypatch.setattr(SubscriptionService, "has_premium_access", _no)


def _google():
    return patch.object(cal, "google_access", AsyncMock(return_value=(MagicMock(), "tok")))


async def test_today_calendar_says_premium(client: AsyncClient, auth_headers: dict, trial_over):
    listing = AsyncMock(return_value=[])
    with _google(), patch.object(cal, "list_upcoming", listing):
        body = (await client.get("/calendar/events", headers=auth_headers)).json()
    assert body["status"] == "premium_required" and body["events"] == []
    assert "Premium" in body["detail"]
    listing.assert_not_awaited()


async def test_chat_calendar_command_is_not_run(user, test_session, trial_over):
    listing = AsyncMock(return_value=[])
    with _google(), patch.object(cal, "list_upcoming", listing):
        context, proposal = await resolve_calendar_command(
            parse_calendar_command("cancel my 4pm meeting"), user.id, test_session
        )
    assert context == CALENDAR_PREMIUM_REQUIRED and proposal is None
    listing.assert_not_awaited()


async def test_change_confirmed_after_trial_ended_is_not_applied(user, test_session, monkeypatch):
    proposal = await ActionService.propose_action(
        user.id,
        "cancel_meeting",
        {"event_id": "a", "title": "Design Review"},
        "change",
        test_session,
    )

    async def _no(*args, **kwargs):
        return False

    monkeypatch.setattr(SubscriptionService, "has_premium_access", _no)
    cancel = AsyncMock()
    with _google(), patch.object(cal, "cancel", cancel):
        result = await ActionService.confirm_action(user.id, str(proposal.id), True, test_session)
    assert result.status == "failed"
    assert result.parameters["requires_premium"] is True
    cancel.assert_not_awaited()


async def test_premium_user_still_gets_the_calendar(user, test_session):
    # A brand-new account is inside its free trial.
    assert await SubscriptionService.has_premium_access_by_id(user.id, test_session)
    assert not await SubscriptionService.has_premium_access_by_id("no-such-user", test_session)


async def test_connected_accounts_can_be_seen_and_removed_after_trial(
    client: AsyncClient, auth_headers: dict, trial_over
):
    listed = await client.get("/connected-accounts", headers=auth_headers)
    assert listed.status_code == 200
    missing = "00000000-0000-0000-0000-000000000000"
    # Not 402: the gate is gone, so an unknown id is simply not found.
    assert (
        await client.get(f"/connected-accounts/{missing}", headers=auth_headers)
    ).status_code == 404
    assert (
        await client.delete(f"/connected-accounts/{missing}", headers=auth_headers)
    ).status_code == 404
    # Connecting a new account is still premium.
    resp = await client.get("/connected-accounts/oauth/google/authorize", headers=auth_headers)
    assert resp.status_code in (402, 503), resp.text


def test_trial_window_is_real():
    # Sanity check on the window the gate relies on.
    fresh = MagicMock(created_at=datetime.now(UTC))
    old = MagicMock(created_at=datetime.now(UTC) - timedelta(days=30))
    assert SubscriptionService._in_trial(fresh) and not SubscriptionService._in_trial(old)
