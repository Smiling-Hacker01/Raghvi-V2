"""Tests for the Google Play provider (purchase + RTDN normalization, pure logic).

The Google Play Developer API calls are stubbed so the mapping logic can be tested
without service-account credentials.
"""

import base64
import json

import pytest

from app.payments.base import PaymentProviderConfig, PaymentProviderError
from app.payments.providers.google_play_provider import GooglePlayProvider


def _provider(rtdn_token: str | None = None) -> GooglePlayProvider:
    return GooglePlayProvider(
        PaymentProviderConfig(
            name="google_play",
            extra={
                "package_name": "com.raghvi.assistant",
                "product_ids": {
                    "premium_monthly": "raghvi_premium_monthly",
                    "premium_annual": "raghvi_premium_annual",
                },
                "rtdn_token": rtdn_token,
            },
        )
    )


def _purchase_body(state: str = "SUBSCRIPTION_STATE_ACTIVE") -> dict:
    return {
        "subscriptionState": state,
        "acknowledgementState": "ACKNOWLEDGEMENT_STATE_PENDING",
        "latestOrderId": "GPA.1234",
        "externalAccountIdentifiers": {"obfuscatedExternalAccountId": "user-xyz"},
        "lineItems": [
            {"productId": "raghvi_premium_monthly", "expiryTime": "2027-01-01T00:00:00Z"}
        ],
    }


def test_normalize_purchase_maps_product_to_plan_and_user():
    p = _provider()
    out = p._normalize_purchase(_purchase_body(), "token-1")
    assert out["plan_id"] == "premium_monthly"
    assert out["user_id"] == "user-xyz"
    assert out["status"] == "active"
    assert out["provider_subscription_id"] == "token-1"
    assert out["current_period_end"] == 1798761600  # 2027-01-01T00:00:00Z


def test_canceled_still_entitled_maps_active():
    p = _provider()
    out = p._normalize_purchase(_purchase_body("SUBSCRIPTION_STATE_CANCELED"), "t")
    assert out["status"] == "active"


def test_expired_maps_canceled():
    p = _provider()
    out = p._normalize_purchase(_purchase_body("SUBSCRIPTION_STATE_EXPIRED"), "t")
    assert out["status"] == "canceled"


def test_on_hold_maps_past_due():
    p = _provider()
    out = p._normalize_purchase(_purchase_body("SUBSCRIPTION_STATE_ON_HOLD"), "t")
    assert out["status"] == "past_due"


def _rtdn_payload(notification_type: int) -> bytes:
    data = {
        "version": "1.0",
        "packageName": "com.raghvi.assistant",
        "subscriptionNotification": {
            "version": "1.0",
            "notificationType": notification_type,
            "purchaseToken": "token-abc",
            "subscriptionId": "raghvi_premium_monthly",
        },
    }
    envelope = {"message": {"data": base64.b64encode(json.dumps(data).encode()).decode()}}
    return json.dumps(envelope).encode()


@pytest.mark.asyncio
async def test_rtdn_renewed_maps_to_payment_succeeded(monkeypatch):
    p = _provider()

    async def _fake_get(token):
        return _purchase_body()

    monkeypatch.setattr(p, "_api_get_subscription", _fake_get)
    event = await p.verify_webhook_signature(_rtdn_payload(2), {})  # 2 = RENEWED
    assert event.event_type == "payment.succeeded"
    assert event.data["provider_subscription_id"] == "token-abc"
    assert event.data["billing_reason"] == "subscription_cycle"


@pytest.mark.asyncio
async def test_rtdn_expired_maps_to_subscription_deleted(monkeypatch):
    p = _provider()

    async def _fake_get(token):
        return _purchase_body("SUBSCRIPTION_STATE_EXPIRED")

    monkeypatch.setattr(p, "_api_get_subscription", _fake_get)
    event = await p.verify_webhook_signature(_rtdn_payload(13), {})  # 13 = EXPIRED
    assert event.event_type == "subscription.deleted"


@pytest.mark.asyncio
async def test_rtdn_rejects_bad_push_token():
    p = _provider(rtdn_token="secret-tok")
    with pytest.raises(PaymentProviderError) as exc:
        await p.verify_webhook_signature(_rtdn_payload(2), {"authorization": "Bearer wrong"})
    assert exc.value.code == "invalid_signature"


@pytest.mark.asyncio
async def test_checkout_not_supported():
    from app.payments.base import CheckoutSessionRequest

    with pytest.raises(PaymentProviderError) as exc:
        await _provider().create_checkout_session(
            CheckoutSessionRequest(
                user_id="u", plan_id="premium_monthly", success_url="x", cancel_url="y"
            )
        )
    assert exc.value.code == "not_supported"
