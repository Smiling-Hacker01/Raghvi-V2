"""Model registry — import all ORM models so they register with SQLAlchemy Base.

This module exists purely so other modules can do:
    from app.models import User, Conversation, ...
without creating circular import issues with app.db.base.
"""

from app.models.action import ActionProposal
from app.models.background_job import BackgroundJob
from app.models.communication import CommunicationItem
from app.models.connected_account import ConnectedAccount
from app.models.conversation import Conversation
from app.models.creator import CreatorProfile
from app.models.device_token import DeviceToken
from app.models.meeting_note import MeetingNote
from app.models.memory import Memory
from app.models.message import Message
from app.models.password_reset_token import PasswordResetToken
from app.models.payment import PaymentTransaction, WebhookEvent
from app.models.refresh_token import RefreshToken
from app.models.reminder import Reminder  # noqa: F401
from app.models.subscription import SubscriptionPlan, UserSubscription
from app.models.task import HabitCheckin, Task
from app.models.user import User
from app.models.voice import SystemVoice, UserVoice

__all__ = [
    "ActionProposal",
    "BackgroundJob",
    "CommunicationItem",
    "ConnectedAccount",
    "Conversation",
    "CreatorProfile",
    "DeviceToken",
    "MeetingNote",
    "Memory",
    "Message",
    "PasswordResetToken",
    "RefreshToken",
    "SubscriptionPlan",
    "User",
    "UserSubscription",
    "HabitCheckin",
    "Task",
    "Reminder",
    "UserVoice",
    "SystemVoice",
    "PaymentTransaction",
    "WebhookEvent",
]
