"""Tests for the Razorpay payment provider (webhook verification + normalization)."""

import hashlib
import hmac
import json

import pytest

from app.payments.base import PaymentProviderConfig, PaymentProviderError
from app.payments.providers.razorpay_provider import RazorpayProvider

SECRET = "whsec_test_123"


def _provider() -> RazorpayProvider:
    return RazorpayProvider(
        PaymentProviderConfig(
            name="razorpay",
            api_key="rzp_test_key",
            webhook_secret=SECRET,
            extra={"key_secret": "secret", "plan_ids": {"premium_monthly": "plan_ABC"}},
        )
    )


def _signed(body: dict) -> tuple[bytes, dict[str, str]]:
    raw = json.dumps(body).encode("utf-8")
    sig = hmac.new(SECRET.encode(), raw, hashlib.sha256).hexdigest()
    return raw, {"x-razorpay-signature": sig}


def _sub_event(event: str, status: str = "active", **extra) -> dict:
    entity = {
        "id": "sub_123",
        "customer_id": "cust_9",
        "status": status,
        "current_end": 1893456000,
        "notes": {"user_id": "u-1", "plan_id": "premium_monthly"},
        **extra,
    }
    return {"event": event, "payload": {"subscription": {"entity": entity}}}


@pytest.mark.asyncio
async def test_activated_maps_to_subscription_created():
    raw, headers = _signed(_sub_event("subscription.activated"))
    event = await _provider().verify_webhook_signature(raw, headers)
    assert event.event_type == "subscription.created"
    assert event.data["user_id"] == "u-1"
    assert event.data["plan_id"] == "premium_monthly"
    assert event.data["provider_subscription_id"] == "sub_123"
    assert event.data["status"] == "active"


@pytest.mark.asyncio
async def test_cancelled_maps_to_subscription_deleted():
    raw, headers = _signed(_sub_event("subscription.cancelled", status="cancelled"))
    event = await _provider().verify_webhook_signature(raw, headers)
    assert event.event_type == "subscription.deleted"


@pytest.mark.asyncio
async def test_first_charge_marked_as_subscription_create():
    body = _sub_event("subscription.charged", paid_count=1)
    body["payload"]["payment"] = {"entity": {"id": "pay_1"}}
    raw, headers = _signed(body)
    event = await _provider().verify_webhook_signature(raw, headers)
    assert event.event_type == "payment.succeeded"
    assert event.data["billing_reason"] == "subscription_create"
    assert event.data["provider_payment_id"] == "pay_1"


@pytest.mark.asyncio
async def test_later_charge_is_a_renewal():
    body = _sub_event("subscription.charged", paid_count=3)
    body["payload"]["payment"] = {"entity": {"id": "pay_3"}}
    raw, headers = _signed(body)
    event = await _provider().verify_webhook_signature(raw, headers)
    assert event.event_type == "payment.succeeded"
    assert event.data["billing_reason"] == "subscription_cycle"


@pytest.mark.asyncio
async def test_invalid_signature_rejected():
    raw, _ = _signed(_sub_event("subscription.activated"))
    with pytest.raises(PaymentProviderError) as exc:
        await _provider().verify_webhook_signature(raw, {"x-razorpay-signature": "deadbeef"})
    assert exc.value.code == "invalid_signature"


@pytest.mark.asyncio
async def test_missing_signature_rejected():
    raw, _ = _signed(_sub_event("subscription.activated"))
    with pytest.raises(PaymentProviderError) as exc:
        await _provider().verify_webhook_signature(raw, {})
    assert exc.value.code == "missing_signature"


@pytest.mark.asyncio
async def test_checkout_requires_mapped_plan():
    with pytest.raises(PaymentProviderError) as exc:
        from app.payments.base import CheckoutSessionRequest

        await _provider().create_checkout_session(
            CheckoutSessionRequest(
                user_id="u-1",
                plan_id="unmapped_plan",
                success_url="https://x/s",
                cancel_url="https://x/c",
                billing_cycle="month",
            )
        )
    assert exc.value.code == "plan_not_mapped"


async def test_checkout_failure_hides_the_provider_error(client, auth_headers, monkeypatch, caplog):
    """The user gets a clear message; Razorpay's wording and code go to the logs."""
    raw_error = "Razorpay API error: The ID provided is invalid or could not be found."

    class FailingProvider:
        provider_name = "razorpay"

        async def create_checkout_session(self, request):
            raise PaymentProviderError(raw_error, provider="razorpay", code="400")

    monkeypatch.setattr("app.api.subscriptions.get_payment_provider", lambda: FailingProvider())
    with caplog.at_level("ERROR", logger="app.api.subscriptions"):
        res = await client.post(
            "/subscriptions/upgrade",
            json={
                "plan_id": "pro",
                "success_url": "https://app.example.test/success",
                "cancel_url": "https://app.example.test/cancel",
            },
            headers=auth_headers,
        )
    assert res.status_code == 400
    detail = res.json()["detail"]
    assert "Razorpay" not in detail and "ID" not in detail
    assert "haven't been charged" in detail
    assert len(detail) <= 140  # the app only shows short server messages
    assert raw_error in caplog.text and "plan=pro" in caplog.text


def test_env_example_uses_the_real_plan_ids():
    """The documented mapping keys must be plans that are actually sold."""
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    example = (root / ".env.example").read_text(encoding="utf-8")
    seed = (root / "scripts" / "seed_subscriptions.py").read_text(encoding="utf-8")
    mappings = [json.loads(m) for m in re.findall(r"^# (\{\"\w+\": .*\})$", example, re.M)]
    assert len(mappings) == 2  # Razorpay and Google Play
    for mapping in mappings:
        assert set(mapping) == {"premium_monthly", "premium_annual"}
        assert all(f'"id": "{plan_id}"' in seed for plan_id in mapping)
