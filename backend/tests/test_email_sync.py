"""Tests for the automatic email-sync scheduler job."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from app.models.connected_account import ConnectedAccount
from app.services.connected_account_service import ConnectedAccountService
from app.services.scheduler import run_email_sync


def _email(user_id: str, active: bool = True) -> ConnectedAccount:
    return ConnectedAccount(
        user_id=user_id,
        account_type="email",
        provider="gmail",
        account_label="Gmail",
        identifier=f"{user_id}@gmail.com",
        is_active=active,
    )


async def test_email_sync_polls_only_active_email_accounts(test_session, user):
    test_session.add(_email(str(user.id)))
    test_session.add(_email("inactive-user", active=False))
    test_session.add(
        ConnectedAccount(
            user_id="wa-user",
            account_type="whatsapp",
            provider="whatsapp",
            account_label="WA",
            identifier="123",
            is_active=True,
        )
    )
    await test_session.commit()

    fake_sync = AsyncMock(return_value=[SimpleNamespace(synced_count=3, status="success")])
    with patch.object(ConnectedAccountService, "sync_all_accounts", new=fake_sync):
        total = await run_email_sync(test_session)

    assert total == 3
    fake_sync.assert_awaited_once()  # only the single active email account's user


async def test_email_sync_with_no_accounts_is_a_noop(test_session):
    with patch.object(ConnectedAccountService, "sync_all_accounts", new=AsyncMock()) as fake_sync:
        total = await run_email_sync(test_session)

    assert total == 0
    fake_sync.assert_not_awaited()
