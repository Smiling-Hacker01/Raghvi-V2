"""Push delivery service — resolves a provider and fans out to a user's devices."""

import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.device_token import DeviceToken
from app.services.push.base import NoOpPushProvider, PushMessage, PushProvider

logger = logging.getLogger(__name__)


def build_push_provider() -> PushProvider:
    """FCM when credentials are configured, otherwise a no-op."""
    settings = get_settings()
    if settings.fcm_project_id and settings.fcm_credentials_path:
        from app.services.push.fcm import FCMProvider

        return FCMProvider(settings.fcm_project_id, settings.fcm_credentials_path)
    # Say so loudly: reminders and briefings then never reach the phone.
    logger.warning(
        "Push notifications are OFF: FCM_PROJECT_ID and FCM_CREDENTIALS_PATH are not set, "
        "so reminders and daily briefings are not sent to phones."
    )
    return NoOpPushProvider()


class PushService:
    """Sends a message to every device a user has registered."""

    _provider: PushProvider | None = None

    @classmethod
    def get_provider(cls) -> PushProvider:
        if cls._provider is None:
            cls._provider = build_push_provider()
        return cls._provider

    @classmethod
    def set_provider(cls, provider: PushProvider | None) -> None:
        """Override the provider (used by tests; pass None to reset)."""
        cls._provider = provider

    @classmethod
    async def send_to_user(cls, user_id: str, message: PushMessage, session: AsyncSession) -> int:
        """Deliver to all of the user's devices; return how many were accepted."""
        tokens = (
            await session.scalars(
                select(DeviceToken.token).where(DeviceToken.user_id == str(user_id))
            )
        ).all()
        if not tokens:
            return 0

        provider = cls.get_provider()
        delivered = 0
        for token in tokens:
            if await provider.send(token, message):
                delivered += 1
        logger.info(f"Push to user {user_id}: {delivered}/{len(tokens)} via {provider.name}")
        return delivered
