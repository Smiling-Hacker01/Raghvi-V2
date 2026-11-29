"""Delivery of outbound user notifications via push."""

import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.reminder import Reminder
from app.services.push import PushMessage, PushService

logger = logging.getLogger(__name__)


class NotificationService:
    """Sends due reminders to the user's registered devices."""

    @staticmethod
    async def deliver_reminder(reminder: Reminder, session: AsyncSession) -> bool:
        """Push one due reminder. Returns True when at least one device accepted it."""
        message = PushMessage(
            title="Task reminder",
            body="You have a task due.",
            data={"type": "reminder", "task_id": str(reminder.task_id)},
        )
        delivered = await PushService.send_to_user(reminder.user_id, message, session)
        return delivered > 0
