"""A webhook is only trusted when a secret is set to check it with.

With an empty secret the signature is an HMAC with an empty key, which anyone can compute,
so a forged "subscription activated" event would give away Premium.
"""

import hashlib
import hmac
import json
import time
from unittest.mock import AsyncMock

import pytest

from app.core.config import get_settings
from app.payments.adapter_builder import reset_payment_provider
from app.payments.webhook_service import PaymentWebhookService

RAZORPAY_EVENT = {
    "event": "subscription.activated",
    "payload": {
        "subscription": {
            "entity": {
                "id": "sub_forged",
                "status": "active",
                "notes": {"user_id": "attacker", "plan_id": "premium_annual"},
            }
        }
    },
}
STRIPE_EVENT = {
    "id": "evt_forged",
    "object": "event",
    "type": "customer.subscription.created",
    "data": {
        "object": {
            "id": "sub_forged",
            "object": "subscription",
            "status": "active",
            "metadata": {"user_id": "attacker", "plan_id": "premium_annual"},
        }
    },
}


def _sign(provider: str, body: dict, secret: str) -> tuple[bytes, dict[str, str]]:
    raw = json.dumps(body).encode()
    if provider == "razorpay":
        return raw, {
            "x-razorpay-signature": hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
        }
    now = int(time.time())
    digest = hmac.new(secret.encode(), f"{now}.".encode() + raw, hashlib.sha256).hexdigest()
    return raw, {"stripe-signature": f"t={now},v1={digest}"}


@pytest.fixture
def handled(monkeypatch):
    """Records the events that got past verification."""
    handle = AsyncMock(return_value={"status": "success"})
    monkeypatch.setattr(PaymentWebhookService, "handle", handle)
    reset_payment_provider()
    yield handle
    reset_payment_provider()


PROVIDERS = [("razorpay", RAZORPAY_EVENT), ("stripe", STRIPE_EVENT)]


@pytest.mark.parametrize("secret", ["", "   "])
@pytest.mark.parametrize(("provider", "event"), PROVIDERS)
async def test_forged_webhook_is_rejected_without_a_secret(
    client, monkeypatch, caplog, handled, provider, event, secret
):
    # Whichever provider is active, every provider's webhook address is reachable.
    monkeypatch.setattr(get_settings(), f"{provider}_webhook_secret", secret)
    raw, headers = _sign(provider, event, secret)
    with caplog.at_level("ERROR", logger="app.api.webhooks"):
        res = await client.post(f"/webhooks/{provider}", content=raw, headers=headers)
    handled.assert_not_awaited()
    assert res.status_code == 503
    assert "secret" not in res.text.lower()  # the caller isn't told what is missing
    assert "webhook secret is not configured" in caplog.text


@pytest.mark.parametrize(("provider", "event"), PROVIDERS)
async def test_only_the_configured_secret_is_accepted(
    client, monkeypatch, handled, provider, event
):
    monkeypatch.setattr(get_settings(), f"{provider}_webhook_secret", "real-secret")
    for wrong in ("", "guess"):
        raw, headers = _sign(provider, event, wrong)
        res = await client.post(f"/webhooks/{provider}", content=raw, headers=headers)
        assert res.status_code == 400
    handled.assert_not_awaited()

    raw, headers = _sign(provider, event, "real-secret")
    res = await client.post(f"/webhooks/{provider}", content=raw, headers=headers)
    assert res.status_code == 200
    handled.assert_awaited_once()
    assert handled.await_args.args[1].data["user_id"] == "attacker"


async def test_garbled_signature_is_rejected_not_a_crash(client, monkeypatch, handled):
    monkeypatch.setattr(get_settings(), "razorpay_webhook_secret", "real-secret")
    res = await client.post(
        "/webhooks/razorpay", content=b"{}", headers={"x-razorpay-signature": b"\xe9\xff"}
    )
    assert res.status_code == 400
    handled.assert_not_awaited()
