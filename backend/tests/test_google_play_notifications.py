"""Google Play notifications are accepted only from our own Pub/Sub subscription.

Tokens here are really signed and really verified; only the download of Google's public
keys is replaced, by the public half of a test key.
"""

import base64
import json
import time
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import jwt
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from google.auth.exceptions import TransportError
from google.oauth2 import id_token

from app.core.config import get_settings
from app.payments.adapter_builder import reset_payment_provider
from app.payments.base import PaymentProviderError
from app.payments.providers.google_play_provider import GooglePlayProvider
from app.payments.webhook_service import PaymentWebhookService

SENDER = "play-push@raghvi.iam.gserviceaccount.com"
AUDIENCE = "https://api.example.test/webhooks/google_play"


def _key_and_cert() -> tuple[rsa.RSAPrivateKey, str]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "test")])
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(1)
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=1))
        .sign(key, hashes.SHA256())
    )
    return key, cert.public_bytes(serialization.Encoding.PEM).decode()


GOOGLE_KEY, GOOGLE_CERT = _key_and_cert()
OTHER_KEY, _ = _key_and_cert()


def _token(key=GOOGLE_KEY, **changes) -> str:
    now = int(time.time())
    claims = {
        "iss": "https://accounts.google.com",
        "aud": AUDIENCE,
        "email": SENDER,
        "email_verified": True,
        "iat": now,
        "exp": now + 600,
        **changes,
    }
    return jwt.encode(claims, key, algorithm="RS256", headers={"kid": "k1"})


def _push(notification_type: int = 2) -> bytes:
    data = {
        "packageName": "com.raghvi.assistant",
        "subscriptionNotification": {
            "notificationType": notification_type,
            "purchaseToken": "token-abc",
            "subscriptionId": "raghvi_premium_monthly",
        },
    }
    encoded = base64.b64encode(json.dumps(data).encode()).decode()
    return json.dumps({"message": {"data": encoded, "messageId": "1"}}).encode()


@pytest.fixture
def lookup(monkeypatch):
    """Google's answer about the purchase."""
    get = AsyncMock(
        return_value={
            "subscriptionState": "SUBSCRIPTION_STATE_ACTIVE",
            "latestOrderId": "GPA.1",
            "lineItems": [
                {"productId": "raghvi_premium_monthly", "expiryTime": "2027-02-01T00:00:00Z"}
            ],
        }
    )
    monkeypatch.setattr(GooglePlayProvider, "_api_get_subscription", get)
    return get


@pytest.fixture
def handled(monkeypatch, lookup):
    """Records the events that got past verification."""
    handle = AsyncMock(return_value={"status": "success"})
    monkeypatch.setattr(PaymentWebhookService, "handle", handle)
    monkeypatch.setattr(id_token, "_fetch_certs", lambda request, url: {"k1": GOOGLE_CERT})
    monkeypatch.setattr(get_settings(), "google_play_rtdn_service_account", SENDER)
    monkeypatch.setattr(get_settings(), "google_play_rtdn_audience", AUDIENCE)
    reset_payment_provider()
    yield handle
    reset_payment_provider()


async def _send(client, token: str | None):
    headers = {"authorization": f"Bearer {token}"} if token else {}
    return await client.post("/webhooks/google_play", content=_push(), headers=headers)


async def test_a_push_from_our_subscription_is_processed(client, handled):
    res = await _send(client, _token())
    assert res.status_code == 200
    event = handled.await_args.args[1]
    assert event.event_type == "payment.succeeded"
    assert event.data["current_period_end"] == 1801440000  # Google's date, 2027-02-01


@pytest.mark.parametrize(
    "token",
    [
        None,
        "not-a-token",
        _token(key=OTHER_KEY),  # not signed by Google
        _token(email="attacker@evil.iam.gserviceaccount.com"),  # genuine, but someone else's
        _token(email_verified=False),
        _token(aud="https://another-service.example"),
        _token(iss="https://evil.example"),
        _token(exp=int(time.time()) - 3600, iat=int(time.time()) - 7200),
    ],
    ids=["none", "junk", "key", "account", "unverified", "audience", "issuer", "expired"],
)
async def test_any_other_sender_is_rejected(client, handled, lookup, token):
    res = await _send(client, token)
    assert res.status_code == 400
    handled.assert_not_awaited()
    lookup.assert_not_awaited()


@pytest.mark.parametrize(
    "setting", ["google_play_rtdn_service_account", "google_play_rtdn_audience"]
)
async def test_nothing_is_accepted_until_the_check_is_configured(
    client, handled, monkeypatch, setting
):
    monkeypatch.setattr(get_settings(), setting, " ")
    res = await _send(client, _token())
    assert res.status_code == 503
    handled.assert_not_awaited()


async def test_unreachable_google_keys_ask_for_a_retry(client, handled, monkeypatch):
    def down(request, url):
        raise TransportError("offline")

    monkeypatch.setattr(id_token, "_fetch_certs", down)
    assert (await _send(client, _token())).status_code == 503
    handled.assert_not_awaited()


async def test_a_failed_purchase_lookup_changes_nothing_and_is_retried(client, handled, lookup):
    """It used to go ahead without Google's data and extend access by a guessed 30 days."""
    lookup.side_effect = PaymentProviderError("busy", provider="google_play", code="500")
    assert (await _send(client, _token())).status_code == 503
    handled.assert_not_awaited()


async def test_an_unknown_purchase_is_ignored_without_endless_retries(client, handled, lookup):
    lookup.side_effect = PaymentProviderError("gone", provider="google_play", code="410")
    assert (await _send(client, _token())).status_code == 200
    assert handled.await_args.args[1].event_type == "ignored"
