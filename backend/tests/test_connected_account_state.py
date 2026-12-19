"""The app's connected-account screen must reflect what the backend really holds."""

from unittest.mock import AsyncMock

import httpx
import pytest

from app.services.google_oauth_service import GoogleOAuthService
from app.services.subscription_service import SubscriptionService

CALLBACK = "/connected-accounts/oauth/google/callback"
BROWSER = {"Accept": "text/html,application/xhtml+xml"}


async def _no_premium(*args, **kwargs) -> bool:
    return False


async def _user_id(client: httpx.AsyncClient, headers: dict[str, str]) -> str:
    resp = await client.get("/auth/me", headers=headers)
    assert resp.status_code == 200
    return resp.json()["id"]


@pytest.fixture
def google_signs_in(monkeypatch):
    """Google accepts the consent and reports the given email for the state's user."""

    def _setup(user_id: str, email: str = "me@gmail.com") -> None:
        monkeypatch.setattr(
            GoogleOAuthService,
            "verify_oauth_state",
            staticmethod(lambda state: (user_id, "Personal Gmail")),
        )
        monkeypatch.setattr(
            GoogleOAuthService,
            "exchange_auth_code",
            AsyncMock(return_value={"access_token": "at", "refresh_token": "rt"}),
        )
        monkeypatch.setattr(
            GoogleOAuthService, "get_google_userinfo", AsyncMock(return_value={"email": email})
        )

    return _setup


async def test_connected_account_is_listed_with_its_email(
    client: httpx.AsyncClient, auth_headers: dict[str, str], google_signs_in
) -> None:
    google_signs_in(await _user_id(client, auth_headers))

    page = await client.get(f"{CALLBACK}?code=c&state=s", headers=BROWSER)
    assert page.status_code == 200
    assert "text/html" in page.headers["content-type"]
    assert "me@gmail.com is now connected to Raghvi" in page.text

    accounts = (await client.get("/connected-accounts", headers=auth_headers)).json()
    assert len(accounts) == 1
    # The app shows this field: it must carry the address Google confirmed.
    assert accounts[0]["identifier"] == "me@gmail.com"
    assert accounts[0]["provider"] == "gmail"
    assert accounts[0]["is_active"] is True


async def test_reconnecting_updates_instead_of_duplicating(
    client: httpx.AsyncClient, auth_headers: dict[str, str], google_signs_in
) -> None:
    google_signs_in(await _user_id(client, auth_headers))
    await client.get(f"{CALLBACK}?code=c&state=s", headers=BROWSER)
    await client.get(f"{CALLBACK}?code=c2&state=s2", headers=BROWSER)

    accounts = (await client.get("/connected-accounts", headers=auth_headers)).json()
    assert len(accounts) == 1


async def test_listing_and_disconnecting_need_no_premium(
    client: httpx.AsyncClient, auth_headers: dict[str, str], google_signs_in, monkeypatch
) -> None:
    google_signs_in(await _user_id(client, auth_headers))
    await client.get(f"{CALLBACK}?code=c&state=s", headers=BROWSER)
    monkeypatch.setattr(SubscriptionService, "has_premium_access", _no_premium)

    listed = await client.get("/connected-accounts", headers=auth_headers)
    assert listed.status_code == 200
    account_id = listed.json()[0]["id"]

    removed = await client.delete(f"/connected-accounts/{account_id}", headers=auth_headers)
    assert removed.status_code == 200
    assert (await client.get("/connected-accounts", headers=auth_headers)).json() == []


async def test_accounts_are_private_to_their_owner(
    client: httpx.AsyncClient, auth_headers: dict[str, str], google_signs_in
) -> None:
    google_signs_in(await _user_id(client, auth_headers))
    await client.get(f"{CALLBACK}?code=c&state=s", headers=BROWSER)

    other = await client.post(
        "/auth/signup",
        json={
            "email": "other@example.com",
            "username": "otheruser",
            "password": "TestPassword123",
            "name": "Other",
            "phone": "1234567891",
        },
    )
    other_headers = {"Authorization": f"Bearer {other.json()['access_token']}"}
    assert (await client.get("/connected-accounts", headers=other_headers)).json() == []


async def test_cancelled_consent_shows_a_page_not_a_validation_error(
    client: httpx.AsyncClient,
) -> None:
    page = await client.get(f"{CALLBACK}?error=access_denied", headers=BROWSER)
    assert page.status_code == 400
    assert "text/html" in page.headers["content-type"]
    assert "cancelled or refused" in page.text


async def test_callback_still_answers_json_to_api_clients(client: httpx.AsyncClient) -> None:
    resp = await client.get(f"{CALLBACK}?error=access_denied")
    assert resp.status_code == 400
    assert "cancelled or refused" in resp.json()["detail"]


async def test_failed_token_exchange_does_not_leak_internals(
    client: httpx.AsyncClient, monkeypatch
) -> None:
    monkeypatch.setattr(
        GoogleOAuthService, "verify_oauth_state", staticmethod(lambda state: ("u1", "Gmail"))
    )
    monkeypatch.setattr(
        GoogleOAuthService,
        "exchange_auth_code",
        AsyncMock(side_effect=RuntimeError("secret-internal-detail")),
    )
    resp = await client.get(f"{CALLBACK}?code=c&state=s")
    assert resp.status_code == 502
    assert "secret-internal-detail" not in resp.text


async def test_missing_google_email_is_a_client_error_not_a_crash(
    client: httpx.AsyncClient, google_signs_in, monkeypatch
) -> None:
    google_signs_in("u1")
    monkeypatch.setattr(GoogleOAuthService, "get_google_userinfo", AsyncMock(return_value={}))
    resp = await client.get(f"{CALLBACK}?code=c&state=s")
    assert resp.status_code == 400
    assert "verified email" in resp.json()["detail"]


async def test_unauthenticated_connect_shortcut_is_gone(client: httpx.AsyncClient) -> None:
    # It linked a Google account to an arbitrary user without any login.
    resp = await client.get("/connected-accounts/oauth/google/connect")
    assert resp.status_code in (404, 405)
