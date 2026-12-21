"""Google Play Billing implementation of the provider-neutral payment contract.

Used for Play Store distribution, where Google requires Play Billing for digital
subscriptions. Unlike hosted-checkout providers, the purchase happens in-app via the
Play Billing Library; the client then sends the purchase token to the backend, which
verifies it with the Google Play Developer API (androidpublisher v3) and activates the
subscription. Renewals / cancellations arrive as Real-time Developer Notifications
(RTDN) delivered through Cloud Pub/Sub to the webhook endpoint.

The service-account OAuth + API calls are isolated in small methods so the pure mapping
logic (purchase state, RTDN notification types) can be unit-tested without credentials.
"""

import asyncio
import base64
import json
import logging
from collections.abc import Mapping
from datetime import datetime
from typing import Any

import httpx

from app.payments.base import (
    WEBHOOK_NOT_CONFIGURED,
    WEBHOOK_RETRY_LATER,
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

_ANDROIDPUBLISHER = "https://androidpublisher.googleapis.com/androidpublisher/v3"
_SCOPE = "https://www.googleapis.com/auth/androidpublisher"

# SubscriptionPurchaseV2.subscriptionState -> application-neutral status.
# CANCELED keeps entitlement until expiry, so it maps to "active" (expires_at ends it).
_STATE_MAP = {
    "SUBSCRIPTION_STATE_ACTIVE": "active",
    "SUBSCRIPTION_STATE_IN_GRACE_PERIOD": "active",
    "SUBSCRIPTION_STATE_CANCELED": "active",
    "SUBSCRIPTION_STATE_ON_HOLD": "past_due",
    "SUBSCRIPTION_STATE_PAUSED": "past_due",
    "SUBSCRIPTION_STATE_PENDING": "trialing",
    "SUBSCRIPTION_STATE_EXPIRED": "canceled",
}

# Play API answers meaning the purchase token is unknown or too old; retrying can't help.
_PURCHASE_GONE = {"400", "404", "410"}

# RTDN subscriptionNotification.notificationType -> (event, is_terminal)
_NOTIFICATION_TYPES = {
    1: "subscription.updated",  # RECOVERED
    2: "payment.succeeded",  # RENEWED
    3: "subscription.updated",  # CANCELED (auto-renew off; entitled until expiry)
    4: "subscription.created",  # PURCHASED
    5: "subscription.updated",  # ON_HOLD
    6: "subscription.updated",  # IN_GRACE_PERIOD
    7: "subscription.updated",  # RESTARTED
    8: "subscription.updated",  # PRICE_CHANGE_CONFIRMED
    9: "subscription.updated",  # DEFERRED
    10: "subscription.updated",  # PAUSED
    11: "subscription.updated",  # PAUSE_SCHEDULE_CHANGED
    12: "subscription.deleted",  # REVOKED
    13: "subscription.deleted",  # EXPIRED
}


class GooglePlayProvider(PaymentProvider):
    """Google Play Billing adapter over the androidpublisher API."""

    def __init__(self, config: PaymentProviderConfig):
        super().__init__(config)
        extra = config.extra or {}
        self.package_name: str = extra.get("package_name") or ""
        self.service_account_json: str = extra.get("service_account_json") or ""
        # our plan_id -> play product id, and the reverse for incoming purchases.
        self.product_ids: dict[str, str] = extra.get("product_ids") or {}
        self.plan_for_product: dict[str, str] = {v: k for k, v in self.product_ids.items()}
        self.rtdn_service_account: str = (extra.get("rtdn_service_account") or "").strip()
        self.rtdn_audience: str = (extra.get("rtdn_audience") or "").strip()
        self._credentials = None

    @property
    def provider_name(self) -> str:
        return "google_play"

    # --- OAuth + raw API (isolated so the mapping logic stays testable) ---------

    def _access_token(self) -> str:
        from google.auth.transport.requests import Request
        from google.oauth2 import service_account

        if self._credentials is None:
            if not self.service_account_json:
                raise PaymentProviderError(
                    "Google Play service account is not configured",
                    provider=self.provider_name,
                    code="not_configured",
                )
            info = self.service_account_json
            if info.strip().startswith("{"):
                data = json.loads(info)
            else:
                with open(info) as fh:
                    data = json.load(fh)
            self._credentials = service_account.Credentials.from_service_account_info(
                data, scopes=[_SCOPE]
            )
        if not self._credentials.valid:
            self._credentials.refresh(Request())
        return self._credentials.token

    async def _api_get_subscription(self, purchase_token: str) -> dict[str, Any]:
        """Fetch SubscriptionPurchaseV2 for a purchase token."""
        url = (
            f"{_ANDROIDPUBLISHER}/applications/{self.package_name}"
            f"/purchases/subscriptionsv2/tokens/{purchase_token}"
        )
        headers = {"Authorization": f"Bearer {self._access_token()}"}
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                resp = await client.get(url, headers=headers)
        except httpx.HTTPError as exc:
            raise PaymentProviderError(
                str(exc), provider=self.provider_name, code="network_error"
            ) from exc
        if resp.status_code >= 400:
            raise PaymentProviderError(
                f"Google Play API error: {resp.text}",
                provider=self.provider_name,
                code=str(resp.status_code),
            )
        return resp.json()

    # --- Purchase verification (primary in-app purchase path) -------------------

    async def verify_purchase(self, product_id: str, purchase_token: str) -> dict[str, Any]:
        """Verify an in-app Play purchase and return normalized subscription fields."""
        raw = await self._api_get_subscription(purchase_token)
        return self._normalize_purchase(raw, purchase_token, product_id)

    def _normalize_purchase(
        self, raw: dict[str, Any], purchase_token: str, product_id: str | None = None
    ) -> dict[str, Any]:
        """Turn a SubscriptionPurchaseV2 body into provider-neutral fields (pure)."""
        line_items = raw.get("lineItems") or []
        first = line_items[0] if line_items else {}
        resolved_product = first.get("productId") or product_id
        external = raw.get("externalAccountIdentifiers") or {}
        return {
            "user_id": external.get("obfuscatedExternalAccountId"),
            "plan_id": self.plan_for_product.get(resolved_product),
            "product_id": resolved_product,
            "provider_subscription_id": purchase_token,
            "provider_customer_id": external.get("obfuscatedExternalAccountId"),
            "status": _STATE_MAP.get(raw.get("subscriptionState", ""), "canceled"),
            "current_period_end": self._iso_to_unix(first.get("expiryTime")),
            "acknowledged": raw.get("acknowledgementState") == "ACKNOWLEDGEMENT_STATE_ACKNOWLEDGED",
            "latest_order_id": raw.get("latestOrderId"),
        }

    async def acknowledge_purchase(self, product_id: str, purchase_token: str) -> None:
        """Acknowledge a purchase so Google does not auto-refund it after 3 days."""
        url = (
            f"{_ANDROIDPUBLISHER}/applications/{self.package_name}"
            f"/purchases/subscriptions/{product_id}/tokens/{purchase_token}:acknowledge"
        )
        headers = {"Authorization": f"Bearer {self._access_token()}"}
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(url, headers=headers, json={})
        if resp.status_code >= 400 and resp.status_code != 410:
            logger.warning("Play acknowledge failed (%s): %s", resp.status_code, resp.text)

    # --- Provider-neutral contract ----------------------------------------------

    async def create_checkout_session(
        self, request: CheckoutSessionRequest
    ) -> CheckoutSessionResponse:
        raise PaymentProviderError(
            "Google Play purchases are made in-app; verify the purchase token instead",
            provider=self.provider_name,
            code="not_supported",
        )

    async def create_customer(
        self, user_id: str, email: str, metadata: dict[str, str] | None = None
    ) -> CustomerData:
        # Play has no server-side customer object; the obfuscated account id is the user.
        return CustomerData(provider_customer_id=user_id, email=email, metadata=metadata)

    async def get_customer(self, customer_id: str) -> CustomerData:
        return CustomerData(provider_customer_id=customer_id)

    async def get_subscription(self, subscription_id: str) -> SubscriptionData:
        # subscription_id is the purchase token for Play.
        normalized = self._normalize_purchase(
            await self._api_get_subscription(subscription_id), subscription_id
        )
        return SubscriptionData(
            provider_subscription_id=subscription_id,
            provider_customer_id=normalized.get("provider_customer_id") or "",
            status=normalized["status"],
            current_period_end=normalized.get("current_period_end"),
            plan_id=normalized.get("plan_id"),
        )

    async def cancel_subscription(self, subscription_id: str) -> bool:
        # subscription_id is "<product_id>:<purchase_token>" so we can address the API.
        product_id, _, token = subscription_id.partition(":")
        if not token:
            logger.warning("Play cancel needs '<product_id>:<token>'; got %s", subscription_id)
            return False
        url = (
            f"{_ANDROIDPUBLISHER}/applications/{self.package_name}"
            f"/purchases/subscriptions/{product_id}/tokens/{token}:cancel"
        )
        headers = {"Authorization": f"Bearer {self._access_token()}"}
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(url, headers=headers, json={})
        return resp.status_code < 400

    async def _authenticate_push(self, headers: Mapping[str, str]) -> None:
        """Check that a push really comes from our Pub/Sub subscription.

        Pub/Sub signs each push with a short-lived Google identity token. It must be signed
        by Google, meant for our audience, and belong to our service account: anyone with a
        Google Cloud project can get a genuine token for an account of their own.
        """
        from google.auth.exceptions import GoogleAuthError, TransportError
        from google.auth.transport.requests import Request
        from google.oauth2 import id_token

        if not self.rtdn_service_account or not self.rtdn_audience:
            raise PaymentProviderError(
                "google_play notification service account or audience is not configured",
                provider=self.provider_name,
                code=WEBHOOK_NOT_CONFIGURED,
            )
        header = headers.get("authorization") or headers.get("Authorization") or ""
        scheme, _, token = header.partition(" ")
        if scheme.lower() != "bearer" or not token:
            raise PaymentProviderError(
                "Missing Pub/Sub identity token",
                provider=self.provider_name,
                code="missing_signature",
            )
        try:
            # Fetches Google's public keys with a blocking client.
            claims = await asyncio.to_thread(
                id_token.verify_oauth2_token, token, Request(), self.rtdn_audience
            )
        except TransportError as exc:
            raise PaymentProviderError(
                f"Could not fetch Google's public keys: {exc}",
                provider=self.provider_name,
                code=WEBHOOK_RETRY_LATER,
            ) from exc
        except (ValueError, GoogleAuthError) as exc:
            raise PaymentProviderError(
                "Invalid Pub/Sub identity token",
                provider=self.provider_name,
                code="invalid_signature",
            ) from exc
        if claims.get("email") != self.rtdn_service_account or not claims.get("email_verified"):
            raise PaymentProviderError(
                "Pub/Sub identity token belongs to another account",
                provider=self.provider_name,
                code="invalid_signature",
            )

    async def verify_webhook_signature(
        self, payload: bytes, headers: Mapping[str, str]
    ) -> PaymentWebhookEvent:
        """Authenticate a Pub/Sub push and normalize the RTDN into an app event."""
        await self._authenticate_push(headers)
        try:
            envelope = json.loads(payload)
            data_b64 = envelope["message"]["data"]
            notification = json.loads(base64.b64decode(data_b64))
        except (ValueError, TypeError, KeyError) as exc:
            raise PaymentProviderError(
                "Invalid RTDN payload",
                provider=self.provider_name,
                code="invalid_payload",
            ) from exc

        event_type, data = await self._normalize_rtdn(notification)
        return PaymentWebhookEvent(event_type=event_type, data=data, event_id=None)

    async def _normalize_rtdn(self, notification: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        """Map an RTDN to an app event, enriching with a fresh purchase lookup."""
        sub = notification.get("subscriptionNotification")
        if not sub:
            # Only subscription notifications are handled; ignore test/voided/one-time.
            return "ignored", {"reason": "non-subscription notification"}

        event_type = _NOTIFICATION_TYPES.get(int(sub.get("notificationType", 0)), "ignored")
        purchase_token = sub.get("purchaseToken", "")
        product_id = sub.get("subscriptionId", "")

        # Google's record of the purchase decides what happens. Acting without it would, for
        # example, extend a renewal by a guessed 30 days.
        try:
            enriched = self._normalize_purchase(
                await self._api_get_subscription(purchase_token), purchase_token, product_id
            )
        except PaymentProviderError as exc:
            if exc.code in _PURCHASE_GONE:
                logger.warning("Ignoring Play notification for an unknown purchase: %s", exc)
                return "ignored", {"reason": "unknown purchase"}
            raise PaymentProviderError(
                f"Could not look up the Play purchase: {exc}",
                provider=self.provider_name,
                code=WEBHOOK_RETRY_LATER,
            ) from exc

        if event_type == "payment.succeeded":
            return event_type, {
                "provider_subscription_id": purchase_token,
                "provider_payment_id": enriched.get("latest_order_id"),
                "billing_reason": "subscription_cycle",
                "current_period_end": enriched.get("current_period_end"),
            }
        data = {
            "user_id": enriched.get("user_id"),
            "plan_id": enriched.get("plan_id"),
            "provider_subscription_id": purchase_token,
            "provider_customer_id": enriched.get("provider_customer_id"),
            "status": enriched.get("status"),
            "current_period_end": enriched.get("current_period_end"),
        }
        return event_type, data

    @staticmethod
    def _iso_to_unix(iso: str | None) -> int | None:
        if not iso:
            return None
        try:
            return int(datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp())
        except (ValueError, TypeError):
            return None
