"""Base payment provider interface."""

from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

# PaymentProviderError.code when a webhook can't be checked because no secret is set.
WEBHOOK_NOT_CONFIGURED = "webhook_not_configured"
# ... and when it can't be checked or completed right now, so it should be sent again.
WEBHOOK_RETRY_LATER = "webhook_retry_later"


@dataclass
class PaymentProviderConfig:
    """Configuration for a payment provider."""

    name: str
    api_key: str | None = None
    publishable_key: str | None = None
    webhook_secret: str | None = None
    extra: dict[str, Any] | None = None


@dataclass
class CheckoutSessionRequest:
    """Request to create a checkout session."""

    user_id: str
    plan_id: str
    success_url: str
    cancel_url: str
    customer_email: str | None = None
    metadata: dict[str, str] | None = None
    amount_cents: int | None = None
    currency: str = "usd"
    billing_cycle: str = "month"
    plan_name: str | None = None


@dataclass
class CheckoutSessionResponse:
    """Response from creating a checkout session."""

    session_id: str
    url: str
    expires_at: int | None = None


@dataclass
class SubscriptionData:
    """Subscription data from provider."""

    provider_subscription_id: str
    provider_customer_id: str
    status: str  # active, canceled, past_due, trialing, etc.
    current_period_end: int | None = None  # Unix timestamp
    plan_id: str | None = None
    # The app user the subscription was created for, when the provider stores it.
    user_id: str | None = None
    # Where the first payment stands, for the app: "active" (paid), "processing" (paid,
    # being confirmed), "not_paid" (checkout not completed) or "cancelled".
    checkout_state: str | None = None


@dataclass
class CustomerData:
    """Customer data from provider."""

    provider_customer_id: str
    email: str | None = None
    metadata: dict[str, str] | None = None


@dataclass
class PaymentWebhookEvent:
    """Provider-neutral representation of a verified webhook event."""

    event_type: str
    data: dict[str, Any]
    event_id: str | None = None


class PaymentProviderError(Exception):
    """Base exception for payment provider errors."""

    def __init__(self, message: str, provider: str, code: str | None = None):
        super().__init__(message)
        self.provider = provider
        self.code = code


class PaymentProvider(ABC):
    """Abstract base class for payment providers."""

    def __init__(self, config: PaymentProviderConfig):
        """Initialize provider with configuration."""
        self.config = config

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Get provider name."""
        pass

    @abstractmethod
    async def create_checkout_session(
        self, request: CheckoutSessionRequest
    ) -> CheckoutSessionResponse:
        """Create a checkout session for subscription upgrade."""
        pass

    @abstractmethod
    async def create_customer(
        self, user_id: str, email: str, metadata: dict[str, str] | None = None
    ) -> CustomerData:
        """Create a customer in the payment provider."""
        pass

    @abstractmethod
    async def get_customer(self, customer_id: str) -> CustomerData:
        """Retrieve customer from provider."""
        pass

    @abstractmethod
    async def get_subscription(self, subscription_id: str) -> SubscriptionData:
        """Retrieve subscription from provider."""
        pass

    async def confirm_checkout(self, session_id: str) -> SubscriptionData | None:
        """The subscription a finished checkout created, read from the provider, so the
        app doesn't have to wait for the webhook. None when this provider can't look a
        checkout up by its session id (access then comes from the webhook)."""
        return None

    @abstractmethod
    async def cancel_subscription(self, subscription_id: str) -> bool:
        """Cancel a subscription at the provider."""
        pass

    def _require_webhook_secret(self) -> str:
        """The secret that webhook signatures are checked with; an error when it isn't set.

        Checking against an empty secret would accept forged webhooks, because anyone can
        compute a signature made with an empty key.
        """
        secret = self.config.webhook_secret or ""
        if not secret.strip():
            raise PaymentProviderError(
                f"{self.provider_name} webhook secret is not configured",
                provider=self.provider_name,
                code=WEBHOOK_NOT_CONFIGURED,
            )
        return secret

    @abstractmethod
    async def verify_webhook_signature(
        self, payload: bytes, headers: Mapping[str, str]
    ) -> PaymentWebhookEvent:
        """Verify a webhook and normalize its event for the application."""
        pass
