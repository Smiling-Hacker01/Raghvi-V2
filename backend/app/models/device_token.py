"""Device token model — push notification registration per user device."""

from uuid import uuid4

from sqlalchemy import Column, DateTime, Index, String, Uuid

from app.db.base import Base, get_utc_now


class DeviceToken(Base):
    """A registered device that can receive push notifications."""

    __tablename__ = "device_tokens"

    id = Column(Uuid, primary_key=True, default=uuid4)
    user_id = Column(String(36), nullable=False, index=True)
    token = Column(String(512), nullable=False, unique=True)
    platform = Column(String(20), nullable=False, default="android")

    created_at = Column(DateTime, nullable=False, default=get_utc_now)
    last_seen_at = Column(DateTime, nullable=False, default=get_utc_now, onupdate=get_utc_now)

    __table_args__ = (Index("ix_device_token_user", "user_id"),)

    def __repr__(self) -> str:
        return f"<DeviceToken user_id={self.user_id} platform={self.platform}>"
