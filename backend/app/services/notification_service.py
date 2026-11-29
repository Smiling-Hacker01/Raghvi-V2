"""Delivery seam for outbound user notifications.

The scheduler calls this when a reminder comes due. Real device delivery
(push / FCM) arrives in P0-2; for now delivery is recorded so the scheduler
pipeline is complete and testable end to end.
"""

import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.reminder import Reminder

logger = logging.getLogger(__name__)


class NotificationService:
    """Sends due reminders to the user. Delivery backend is pluggable."""

    @staticmethod
    async def deliver_reminder(reminder: Reminder, session: AsyncSession) -> bool:
        """Deliver one due reminder. Returns True when accepted for delivery."""
        logger.info(
            f"Reminder due for user {reminder.user_id}: "
            f"task={reminder.task_id} type={reminder.reminder_type}"
        )
        return True
