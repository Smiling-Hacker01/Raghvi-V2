"""When Google ends our access: stop syncing, tell the user once, resume on reconnect."""

import json
from unittest.mock import AsyncMock, patch

import aiohttp
import pytest
from sqlalchemy import update

from app.models.connected_account import ConnectedAccount
from app.models.device_token import DeviceToken
from app.services.calendar_service import google_access
from app.services.connected_account_service import ConnectedAccountService
from app.services.email_lookup import check_email_context
from app.services.google_oauth_service import GoogleAccessRevokedError
from app.services.push import FakePushProvider, PushService
from app.services.scheduler import run_email_sync

REFRESH = "app.services.google_oauth_service.GoogleOAuthService.refresh_access_token"
REVOKED_BODY = json.dumps(
    {"error": "invalid_grant", "error_description": "Token has been expired or revoked."}
)


@pytest.fixture
def push():
    provider = FakePushProvider()
    PushService.set_provider(provider)
    yield provider
    PushService.set_provider(None)


async def _connect(session, user, email: str, **creds) -> ConnectedAccount:
    account = ConnectedAccount(
        user_id=str(user.id),
        account_type="email",
        provider="gmail",
        account_label=email.split("@")[0],
        identifier=email,
        encrypted_credentials=ConnectedAccountService.encrypt_credentials(
            str(user.id), {"auth_type": "oauth2", "refresh_token": email, **creds}
        ),
    )
    session.add(account)
    await session.commit()
    return account


@pytest.fixture
async def account(test_session, user) -> ConnectedAccount:
    test_session.add(DeviceToken(user_id=str(user.id), token="phone", platform="android"))
    return await _connect(test_session, user, "me@example.com", access_token="old")


class _Http:
    """Stands in for aiohttp.ClientSession; every POST gets the given response."""

    def __init__(self, status: int, body: str) -> None:
        self.status, self._body = status, body

    def __call__(self, *args, **kwargs):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    def post(self, *args, **kwargs):
        return self

    async def text(self) -> str:
        return self._body


@pytest.fixture
def google_client(monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "google_oauth_client_id", "id")
    monkeypatch.setattr(get_settings(), "google_oauth_client_secret", "secret")


async def test_revoked_token_stops_syncing_and_notifies_once(
    test_session, user, account, push, google_client
):
    with patch.object(aiohttp, "ClientSession", _Http(400, REVOKED_BODY)):
        await run_email_sync(test_session)
    assert account.needs_reauth is True
    assert [m.data["type"] for _, m in push.sent] == ["account_reconnect"]
    assert "me@example.com" in push.sent[0][1].body

    refresh = AsyncMock()
    with patch(REFRESH, refresh):
        await run_email_sync(test_session)
        results = await ConnectedAccountService.sync_all_accounts(str(user.id), test_session)
    refresh.assert_not_awaited()
    assert [r.status for r in results] == ["needs_reauth"]
    assert len(push.sent) == 1


@pytest.mark.parametrize(
    ("status", "body"),
    [
        (400, '{"error": "invalid_request"}'),
        (401, '{"error": "invalid_client"}'),
        (503, "<html>try later</html>"),
        (400, "not json"),
    ],
)
async def test_other_failures_do_not_ask_to_reconnect(
    test_session, user, account, push, google_client, status, body
):
    with patch.object(aiohttp, "ClientSession", _Http(status, body)):
        results = await ConnectedAccountService.sync_all_accounts(str(user.id), test_session)
    assert results[0].status == "error"
    assert not account.needs_reauth
    assert push.sent == []


async def test_reconnecting_clears_the_flag(test_session, user, account, push):
    await ConnectedAccountService.mark_needs_reauth(account, test_session)
    reconnect = ConnectedAccountService.connect_google_oauth
    # Without a new refresh token the revoked one would still be in use.
    await reconnect(str(user.id), account.identifier, {"access_token": "a"}, session=test_session)
    assert account.needs_reauth is True
    tokens = {"access_token": "a", "refresh_token": "new"}
    again = await reconnect(str(user.id), account.identifier, tokens, session=test_session)
    assert again.id == account.id and again.needs_reauth is False


async def test_a_late_failure_does_not_undo_a_reconnect(test_session, user, account, push):
    """The old token's failure arrives after the user has already reconnected."""
    fresh = ConnectedAccountService.encrypt_credentials(str(user.id), {"refresh_token": "new"})
    await test_session.execute(
        update(ConnectedAccount)
        .values(encrypted_credentials=fresh)
        .execution_options(synchronize_session=False)
    )
    await test_session.commit()
    await ConnectedAccountService.mark_needs_reauth(account, test_session)
    await test_session.refresh(account)
    assert account.needs_reauth is False
    assert push.sent == []


async def test_a_failed_notification_does_not_break_the_sync(test_session, user, account):
    with (
        patch(REFRESH, AsyncMock(side_effect=GoogleAccessRevokedError("gone"))),
        patch.object(PushService, "send_to_user", AsyncMock(side_effect=RuntimeError("fcm"))),
    ):
        result = await ConnectedAccountService.sync_account(str(user.id), account.id, test_session)
    assert result.status == "needs_reauth"
    assert account.needs_reauth is True


async def test_calendar_uses_a_working_account_over_a_revoked_one(
    test_session, user, account, push
):
    async def refresh(token: str) -> str:
        if token == "me@example.com":
            raise GoogleAccessRevokedError("gone")
        return "fresh"

    with patch(REFRESH, side_effect=refresh):
        # Alone: returned with its old token, so Google's refusal becomes "reconnect".
        assert await google_access(str(user.id), test_session) == (account, "old")
        work = await _connect(test_session, user, "work@example.com")
        assert await google_access(str(user.id), test_session) == (work, "fresh")
    assert account.needs_reauth is True
    assert len(push.sent) == 1


async def test_chat_says_reconnect_instead_of_no_new_mail(test_session, user, account, push):
    await ConnectedAccountService.mark_needs_reauth(account, test_session)
    context = await check_email_context({}, str(user.id), test_session, "Asia/Kolkata")
    assert "me@example.com" in context
    assert "reconnect" in context and "never say there is no new mail" in context


async def test_account_response_shows_reconnect_needed(test_session, user, account, push):
    assert ConnectedAccountService.to_response(account).needs_reauth is False
    await ConnectedAccountService.mark_needs_reauth(account, test_session)
    assert ConnectedAccountService.to_response(account).needs_reauth is True
