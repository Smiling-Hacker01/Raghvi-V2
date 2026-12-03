"""Background job model — a durable queue for deferred work (e.g. extraction)."""

from uuid import uuid4

from sqlalchemy import JSON, Column, DateTime, Index, Integer, String, Text, Uuid

from app.db.base import Base, get_utc_now


class BackgroundJob(Base):
    """A unit of deferred work, retried by the scheduler until done or exhausted."""

    __tablename__ = "background_jobs"

    id = Column(Uuid, primary_key=True, default=uuid4)
    user_id = Column(String(36), nullable=True, index=True)
    job_type = Column(String(50), nullable=False)
    payload = Column(JSON, nullable=False, default=dict)

    status = Column(String(20), nullable=False, default="pending")  # pending/running/done/failed
    attempts = Column(Integer, nullable=False, default=0)
    max_attempts = Column(Integer, nullable=False, default=3)
    last_error = Column(Text, nullable=True)

    created_at = Column(DateTime, nullable=False, default=get_utc_now)
    updated_at = Column(DateTime, nullable=False, default=get_utc_now, onupdate=get_utc_now)

    __table_args__ = (Index("ix_background_job_status", "status"),)

    def __repr__(self) -> str:
        return f"<BackgroundJob type={self.job_type} status={self.status} attempts={self.attempts}>"
