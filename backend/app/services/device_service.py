"""Device token registration for push notifications."""

import logging

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import get_utc_now
from app.models.device_token import DeviceToken

logger = logging.getLogger(__name__)


class DeviceService:
    """Manages a user's registered push devices."""

    @staticmethod
    async def register(
        user_id: str, token: str, platform: str, session: AsyncSession
    ) -> DeviceToken:
        """Register a device token, re-assigning it if it already exists."""
        if not token or not token.strip():
            raise ValueError("Device token cannot be empty")

        existing = await session.scalar(select(DeviceToken).where(DeviceToken.token == token))
        if existing:
            existing.user_id = str(user_id)
            existing.platform = platform
            existing.last_seen_at = get_utc_now()
            await session.commit()
            return existing

        device = DeviceToken(user_id=str(user_id), token=token, platform=platform)
        session.add(device)
        await session.commit()
        await session.refresh(device)
        logger.info(f"Registered {platform} device for user {user_id}")
        return device

    @staticmethod
    async def unregister(user_id: str, token: str, session: AsyncSession) -> bool:
        """Remove a device token owned by the user. Returns False if not found."""
        device = await session.scalar(
            select(DeviceToken).where(
                and_(DeviceToken.token == token, DeviceToken.user_id == str(user_id))
            )
        )
        if not device:
            return False
        await session.delete(device)
        await session.commit()
        return True
