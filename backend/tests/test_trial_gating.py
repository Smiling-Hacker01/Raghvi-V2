"""Tests for the free-trial window and premium-feature gating.

Covers:
- the trial window computed from a user's signup date (SubscriptionService);
- has_premium_access (paid subscription OR unexpired trial);
- the require_premium dependency returning 402 for free, trial-expired users
  while letting in-trial users through.
"""

from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient

from app.services.subscription_service import TRIAL_DAYS, SubscriptionService


class _FakeUser:
    def __init__(self, created_at):
        self.id = "user-123"
        self.created_at = created_at


def _premium_stub(value: bool):
    async def _stub(*args, **kwargs):
        return value

    return _stub


# ---------------------------------------------------------------------------
# Trial window (pure logic)
# ---------------------------------------------------------------------------


def test_in_trial_true_for_new_user():
    user = _FakeUser(datetime.now(UTC))
    assert SubscriptionService._in_trial(user) is True


def test_in_trial_false_after_window():
    user = _FakeUser(datetime.now(UTC) - timedelta(days=TRIAL_DAYS + 1))
    assert SubscriptionService._in_trial(user) is False


def test_in_trial_true_when_created_at_missing():
    # A freshly constructed, not-yet-persisted user is treated as in trial.
    assert SubscriptionService._in_trial(_FakeUser(None)) is True


def test_in_trial_handles_naive_datetime():
    # SQLite stores naive datetimes; they must be read as UTC, not crash.
    naive = datetime.now(UTC).replace(tzinfo=None)
    assert SubscriptionService._in_trial(_FakeUser(naive)) is True


def test_trial_days_remaining_counts_down():
    assert SubscriptionService.trial_days_remaining(_FakeUser(datetime.now(UTC))) == TRIAL_DAYS
    expired = _FakeUser(datetime.now(UTC) - timedelta(days=TRIAL_DAYS + 1))
    assert SubscriptionService.trial_days_remaining(expired) == 0


# ---------------------------------------------------------------------------
# has_premium_access
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_access_granted_during_trial_without_subscription(monkeypatch):
    monkeypatch.setattr(SubscriptionService, "is_premium_user", _premium_stub(False))
    user = _FakeUser(datetime.now(UTC))
    assert await SubscriptionService.has_premium_access(user, None) is True


@pytest.mark.asyncio
async def test_access_denied_after_trial_without_subscription(monkeypatch):
    monkeypatch.setattr(SubscriptionService, "is_premium_user", _premium_stub(False))
    user = _FakeUser(datetime.now(UTC) - timedelta(days=TRIAL_DAYS + 1))
    assert await SubscriptionService.has_premium_access(user, None) is False


@pytest.mark.asyncio
async def test_access_granted_for_paid_user_after_trial(monkeypatch):
    monkeypatch.setattr(SubscriptionService, "is_premium_user", _premium_stub(True))
    user = _FakeUser(datetime.now(UTC) - timedelta(days=TRIAL_DAYS + 1))
    assert await SubscriptionService.has_premium_access(user, None) is True


# ---------------------------------------------------------------------------
# require_premium dependency (integration, via a gated endpoint)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_premium_endpoint_allows_in_trial_user(client: AsyncClient, auth_headers: dict):
    """A freshly signed-up user is inside the trial and must not be paywalled."""
    resp = await client.post("/connected-accounts/sync-all", headers=auth_headers)
    assert resp.status_code != 402, resp.text


@pytest.mark.asyncio
async def test_premium_endpoint_blocks_free_user(
    client: AsyncClient, auth_headers: dict, monkeypatch
):
    """Once access lapses, the gated router returns 402 Payment Required."""
    monkeypatch.setattr(SubscriptionService, "has_premium_access", _premium_stub(False))
    resp = await client.post("/connected-accounts/sync-all", headers=auth_headers)
    assert resp.status_code == 402, resp.text


@pytest.mark.asyncio
async def test_premium_endpoint_requires_auth(client: AsyncClient):
    """Gating never weakens auth: anonymous callers are still rejected."""
    resp = await client.post("/connected-accounts/sync-all")
    assert resp.status_code == 401
