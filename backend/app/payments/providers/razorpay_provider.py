"""Razorpay implementation of the provider-neutral payment contract.

Used for interim (sideloaded / non-Play-Store) billing in India: Razorpay Subscriptions
support UPI AutoPay, cards and netbanking. Razorpay event names and payloads stay inside
this class and are translated to the application's provider-neutral vocabulary.

Implemented against the Razorpay REST API with httpx (no extra SDK dependency); webhook
signatures are verified with a stdlib HMAC-SHA256 comparison.
"""

import contextlib
import hashlib
import hmac
import json
import logging
from collections.abc import Mapping
from typing import Any

import httpx

from app.payments.base import (
    CheckoutSessionRequest,
    CheckoutSessionResponse,
    CustomerData,
    PaymentProvider,
    PaymentProviderConfig,
    PaymentProviderError,
    PaymentWebhookEvent,
    SubscriptionData,
)

logger = logging.getLogger(__name__)

_API_BASE = "https://api.razorpay.com/v1"

# Razorpay subscription status -> application-neutral status.
_STATUS_MAP = {
    "active": "active",
    "created": "trialing",
    "authenticated": "trialing",
    "pending": "past_due",
    "halted": "unpaid",
    "paused": "past_due",
    "cancelled": "canceled",
    "completed": "canceled",
    "expired": "canceled",
}

# Razorpay subscription status -> where the user's first payment stands.
_CHECKOUT_STATE = {
    "active": "active",
    "authenticated": "processing",
    "pending": "processing",
    "created": "not_paid",
    "cancelled": "cancelled",
    "completed": "cancelled",
    "expired": "cancelled",
    "halted": "cancelled",
}

# Billing cycles -> how many cycles a subscription runs before Razorpay completes it.
_TOTAL_COUNT = {"month": 120, "year": 10, "week": 520, "day": 3650}


class RazorpayProvider(PaymentProvider):
    """Razorpay adapter built on the REST API."""

    def __init__(self, config: PaymentProviderConfig):
        super().__init__(config)
        self.key_id = config.api_key or ""
        extra = config.extra or {}
        self.key_secret = extra.get("key_secret") or ""
        self.plan_ids: dict[str, str] = extra.get("plan_ids") or {}

    @property
    def provider_name(self) -> str:
        return "razorpay"

    def _auth(self) -> tuple[str, str]:
        return (self.key_id, self.key_secret)

    async def _request(self, method: str, path: str, **kwargs) -> dict[str, Any]:
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                resp = await client.request(
                    method, f"{_API_BASE}{path}", auth=self._auth(), **kwargs
                )
        except httpx.HTTPError as exc:
            raise PaymentProviderError(
                str(exc), provider=self.provider_name, code="network_error"
            ) from exc
        if resp.status_code >= 400:
            detail = resp.text
            with contextlib.suppress(Exception):
                detail = resp.json().get("error", {}).get("description", detail)
            raise PaymentProviderError(
                f"Razorpay API error: {detail}",
                provider=self.provider_name,
                code=str(resp.status_code),
            )
        return resp.json()

    async def create_checkout_session(
        self, request: CheckoutSessionRequest
    ) -> CheckoutSessionResponse:
        """Create a Razorpay subscription and return its hosted authorization link."""
        razorpay_plan_id = self.plan_ids.get(request.plan_id)
        if not razorpay_plan_id:
            raise PaymentProviderError(
                f"No Razorpay plan mapped for '{request.plan_id}'",
                provider=self.provider_name,
                code="plan_not_mapped",
            )
        notes = dict(request.metadata or {})
        notes.update(user_id=request.user_id, plan_id=request.plan_id)
        body = {
            "plan_id": razorpay_plan_id,
            "total_count": _TOTAL_COUNT.get(request.billing_cycle, 120),
            "customer_notify": 1,
            "notes": notes,
        }
        data = await self._request("POST", "/subscriptions", json=body)
        return CheckoutSessionResponse(
            session_id=data["id"],
            url=data.get("short_url", ""),
            expires_at=data.get("end_at"),
        )

    async def create_customer(
        self, user_id: str, email: str, metadata: dict[str, str] | None = None
    ) -> CustomerData:
        notes = dict(metadata or {})
        notes["user_id"] = user_id
        data = await self._request(
            "POST", "/customers", json={"email": email, "notes": notes, "fail_existing": 0}
        )
        return CustomerData(
            provider_customer_id=data["id"],
            email=data.get("email"),
            metadata=data.get("notes") or None,
        )

    async def get_customer(self, customer_id: str) -> CustomerData:
        data = await self._request("GET", f"/customers/{customer_id}")
        return CustomerData(
            provider_customer_id=data["id"],
            email=data.get("email"),
            metadata=data.get("notes") or None,
        )

    async def get_subscription(self, subscription_id: str) -> SubscriptionData:
        data = await self._request("GET", f"/subscriptions/{subscription_id}")
        return self._to_subscription_data(data)

    async def confirm_checkout(self, session_id: str) -> SubscriptionData | None:
        # The checkout's session id is the Razorpay subscription id.
        return await self.get_subscription(session_id)

    async def cancel_subscription(self, subscription_id: str) -> bool:
        await self._request(
            "POST", f"/subscriptions/{subscription_id}/cancel", json={"cancel_at_cycle_end": 0}
        )
        return True

    async def verify_webhook_signature(
        self, payload: bytes, headers: Mapping[str, str]
    ) -> PaymentWebhookEvent:
        """Verify the Razorpay HMAC-SHA256 signature and normalize the event."""
        secret = self._require_webhook_secret().encode("utf-8")
        signature = headers.get("x-razorpay-signature") or headers.get("X-Razorpay-Signature")
        if not signature:
            raise PaymentProviderError(
                "Missing Razorpay signature header",
                provider=self.provider_name,
                code="missing_signature",
            )
        expected = hmac.new(secret, payload, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected.encode(), signature.encode()):
            raise PaymentProviderError(
                "Invalid webhook signature",
                provider=self.provider_name,
                code="invalid_signature",
            )
        try:
            body = json.loads(payload)
        except (ValueError, TypeError) as exc:
            raise PaymentProviderError(
                "Invalid webhook payload",
                provider=self.provider_name,
                code="invalid_payload",
            ) from exc

        event_type, data = self._normalize_webhook(body)
        return PaymentWebhookEvent(
            event_type=event_type,
            data=data,
            event_id=headers.get("x-razorpay-event-id") or headers.get("X-Razorpay-Event-Id"),
        )

    def _normalize_webhook(self, body: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        """Translate a Razorpay webhook into the application's event vocabulary."""
        event = body.get("event", "")
        payload = body.get("payload", {})
        sub = (payload.get("subscription") or {}).get("entity", {}) or {}
        payment = (payload.get("payment") or {}).get("entity", {}) or {}
        notes = sub.get("notes") or {}

        base = {
            "user_id": notes.get("user_id"),
            "plan_id": notes.get("plan_id"),
            "provider_subscription_id": sub.get("id"),
            "provider_customer_id": sub.get("customer_id"),
            "status": _STATUS_MAP.get(sub.get("status", ""), sub.get("status")),
            "current_period_end": sub.get("current_end"),
        }

        if event == "subscription.activated":
            return "subscription.created", base
        if event in {"subscription.updated", "subscription.pending", "subscription.paused"}:
            return "subscription.updated", base
        if event in {"subscription.cancelled", "subscription.completed", "subscription.halted"}:
            return "subscription.deleted", base
        if event == "subscription.charged":
            # Razorpay fires this for the first charge too; mark it so renewal isn't
            # double-counted (the subscription-create flow already granted access).
            is_initial = int(sub.get("paid_count", 0)) <= 1
            return "payment.succeeded", {
                **base,
                "provider_subscription_id": sub.get("id"),
                "provider_payment_id": payment.get("id"),
                "billing_reason": "subscription_create" if is_initial else "subscription_cycle",
                "current_period_end": sub.get("current_end"),
            }
        if event == "payment.failed":
            return "payment.failed", {
                "provider_subscription_id": sub.get("id"),
                "provider_payment_id": payment.get("id"),
            }
        return event, base

    def _to_subscription_data(self, data: dict[str, Any]) -> SubscriptionData:
        notes = data.get("notes") or {}
        return SubscriptionData(
            provider_subscription_id=data["id"],
            provider_customer_id=data.get("customer_id", ""),
            status=_STATUS_MAP.get(data.get("status", ""), data.get("status", "")),
            current_period_end=data.get("current_end"),
            plan_id=notes.get("plan_id"),
            user_id=notes.get("user_id"),
            checkout_state=_CHECKOUT_STATE.get(data.get("status", "")),
        )
