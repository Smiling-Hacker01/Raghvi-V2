"""After paying, premium starts as soon as the app comes back: the backend asks the
payment provider instead of waiting for a webhook that can take minutes to arrive."""

import pytest

from app.payments.base import PaymentProviderError, SubscriptionData
from app.payments.webhook_service import PaymentWebhookService


class FakeProvider:
    """Answers confirm_checkout like Razorpay would for one subscription."""

    provider_name = "razorpay"

    def __init__(self, data: SubscriptionData | None = None, error: bool = False):
        self.data = data
        self.error = error
        self.asked: list[str] = []

    async def confirm_checkout(self, session_id: str):
        self.asked.append(session_id)
        if self.error:
            raise PaymentProviderError("timeout", provider="razorpay", code="503")
        return self.data


async def _user_id(client, headers) -> str:
    return (await client.get("/auth/me", headers=headers)).json()["id"]


def _sub(user_id: str, status: str = "active", checkout_state: str = "active") -> SubscriptionData:
    return SubscriptionData(
        provider_subscription_id="sub_123",
        provider_customer_id="cust_9",
        status=status,
        checkout_state=checkout_state,
        current_period_end=1893456000,
        plan_id="pro",
        user_id=user_id,
    )


async def _confirm(client, headers, monkeypatch, provider):
    monkeypatch.setattr("app.api.subscriptions.get_payment_provider", lambda: provider)
    return await client.post(
        "/subscriptions/confirm", json={"session_id": "sub_123"}, headers=headers
    )


@pytest.mark.asyncio
async def test_paid_checkout_starts_premium_right_away(client, auth_headers, monkeypatch):
    provider = FakeProvider(_sub(await _user_id(client, auth_headers)))
    res = await _confirm(client, auth_headers, monkeypatch, provider)
    assert res.status_code == 200
    assert res.json() == {"status": "active", "plan_id": "pro"}
    me = (await client.get("/subscriptions/me", headers=auth_headers)).json()
    assert (me["plan_id"], me["provider_subscription_id"], me["is_active"]) == (
        "pro",
        "sub_123",
        True,
    )
    # Asking again doesn't need the provider: it's already on.
    again = await _confirm(client, auth_headers, monkeypatch, provider)
    assert again.json()["status"] == "active"
    assert provider.asked == ["sub_123"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "checkout_state", "answer"),
    [
        # "authenticated": paid, Razorpay hasn't made it active yet.
        ("trialing", "processing", "processing"),
        # "created": the user left the payment page without paying.
        ("trialing", "not_paid", "not_paid"),
        ("canceled", "cancelled", "cancelled"),
    ],
)
async def test_unpaid_checkout_says_where_it_stands(
    client, auth_headers, monkeypatch, status, checkout_state, answer
):
    user_id = await _user_id(client, auth_headers)
    provider = FakeProvider(_sub(user_id, status=status, checkout_state=checkout_state))
    res = await _confirm(client, auth_headers, monkeypatch, provider)
    assert res.json() == {"status": answer}
    assert (await client.get("/subscriptions/me", headers=auth_headers)).status_code == 404


@pytest.mark.asyncio
async def test_someone_elses_checkout_cannot_be_claimed(client, auth_headers, monkeypatch):
    res = await _confirm(client, auth_headers, monkeypatch, FakeProvider(_sub("another-user")))
    assert res.status_code == 404
    assert (await client.get("/subscriptions/me", headers=auth_headers)).status_code == 404


@pytest.mark.asyncio
async def test_provider_unreachable_is_reported_not_hidden(client, auth_headers, monkeypatch):
    res = await _confirm(client, auth_headers, monkeypatch, FakeProvider(error=True))
    assert res.status_code == 503
    assert "try again" in res.json()["detail"]


@pytest.mark.asyncio
async def test_webhook_only_provider_says_processing(client, auth_headers, monkeypatch):
    res = await _confirm(client, auth_headers, monkeypatch, FakeProvider(data=None))
    assert res.json() == {"status": "processing"}


@pytest.mark.asyncio
async def test_razorpay_confirm_reads_the_subscription(monkeypatch):
    from tests.test_razorpay_provider import _provider

    provider = _provider()
    calls = []

    async def fake_request(method, path, **kwargs):
        calls.append((method, path))
        return {
            "id": "sub_123",
            "customer_id": "cust_9",
            "status": "active",
            "current_end": 1893456000,
            "notes": {"user_id": "u-1", "plan_id": "premium_monthly"},
        }

    monkeypatch.setattr(provider, "_request", fake_request)
    found = await provider.confirm_checkout("sub_123")
    assert calls == [("GET", "/subscriptions/sub_123")]
    assert (found.status, found.user_id, found.plan_id) == ("active", "u-1", "premium_monthly")
    assert found.checkout_state == "active"


@pytest.mark.parametrize(
    ("razorpay_status", "state"),
    [
        ("created", "not_paid"),
        ("authenticated", "processing"),
        ("active", "active"),
        ("cancelled", "cancelled"),
        ("expired", "cancelled"),
        ("halted", "cancelled"),
    ],
)
def test_razorpay_status_becomes_a_checkout_state(razorpay_status, state):
    from tests.test_razorpay_provider import _provider

    data = _provider()._to_subscription_data({"id": "sub_1", "status": razorpay_status})
    assert data.checkout_state == state


@pytest.mark.asyncio
async def test_first_charge_before_activation_starts_premium(user, test_session):
    """Razorpay may send "charged" before "activated": access must not wait for it."""
    from app.services.subscription_service import SubscriptionService

    user_id = user.id
    result = await PaymentWebhookService._payment_succeeded(
        "razorpay",
        {
            "user_id": user_id,
            "plan_id": "pro",
            "provider_subscription_id": "sub_123",
            "provider_customer_id": "cust_9",
            "status": "active",
            "billing_reason": "subscription_create",
            "current_period_end": 1893456000,
        },
        test_session,
    )
    assert result["status"] == "success"
    sub = await SubscriptionService.get_user_subscription(user_id, test_session)
    assert sub is not None and sub.provider_subscription_id == "sub_123"


@pytest.mark.asyncio
async def test_renewal_for_unknown_subscription_is_still_not_found(test_session):
    result = await PaymentWebhookService._payment_succeeded(
        "razorpay",
        {"provider_subscription_id": "sub_missing", "billing_reason": "subscription_cycle"},
        test_session,
    )
    assert result == {"status": "not_found"}
