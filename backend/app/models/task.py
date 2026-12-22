"""Task model — user goals and todo items."""

from datetime import UTC, datetime
from enum import StrEnum
from uuid import uuid4

from sqlalchemy import (
    Boolean,
    Column,
    Date,
    DateTime,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)

from app.db.base import Base


class TaskStatus(StrEnum):
    """Task lifecycle states."""

    PENDING = "pending"  # Not started
    IN_PROGRESS = "in_progress"  # Started
    COMPLETED = "completed"  # Done
    FAILED = "failed"  # Its day (or deadline) passed and it wasn't done
    ARCHIVED = "archived"  # Inactive, or dropped by the user


class TaskKind(StrEnum):
    """How a task lives.

    - TASK: one-off, for one day (today's list by default). Not done by the end of its
      day, it is FAILED.
    - HABIT: done every day (gym, padhai). Each day is checked off on its own
      (HabitCheckin); a day not done is a miss. The habit itself stays open.
    - GOAL: longer work with a deadline (exam, project). Past the deadline it is overdue
      until the user extends it, finishes it or gives up on it.
    """

    TASK = "task"
    HABIT = "habit"
    GOAL = "goal"


OPEN_STATUSES = (TaskStatus.PENDING, TaskStatus.IN_PROGRESS)


class TaskPriority(StrEnum):
    """Task priority levels."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    URGENT = "urgent"


class Task(Base):
    """User task/goal.

    Represents a goal or task the user wants to accomplish.
    Can be created manually or extracted from chat.
    Integrated with memory system for context.
    """

    __tablename__ = "tasks"

    id = Column(Uuid, primary_key=True, default=uuid4)
    user_id = Column(String(36), nullable=False, index=True)

    # Task content
    title = Column(String(500), nullable=False)
    description = Column(Text, nullable=True)

    # Status & priority
    status = Column(String(20), default=TaskStatus.PENDING, nullable=False)
    kind = Column(String(20), default=TaskKind.TASK, server_default="task", nullable=False)
    priority = Column(String(20), default=TaskPriority.MEDIUM, nullable=False)

    # Dates
    created_at = Column(
        DateTime,
        nullable=False,
        default=lambda: datetime.now(UTC).replace(tzinfo=None),
    )
    updated_at = Column(
        DateTime,
        nullable=False,
        default=lambda: datetime.now(UTC).replace(tzinfo=None),
        onupdate=lambda: datetime.now(UTC).replace(tzinfo=None),
    )
    due_date = Column(DateTime, nullable=True)
    completed_at = Column(DateTime, nullable=True)
    failed_at = Column(DateTime, nullable=True)
    # Habits: the local "HH:MM" of the daily reminder, if the user gave one.
    remind_time = Column(String(5), nullable=True)
    # When Raghvi last asked about it after it slipped (so she asks once, not daily).
    followed_up_at = Column(DateTime, nullable=True)
    # How often its day or deadline has been moved.
    reschedule_count = Column(Integer, default=0, server_default="0", nullable=False)

    # Metadata
    tags = Column(String(500), nullable=True)  # Comma-separated
    auto_extracted = Column(Boolean, default=False, nullable=False)  # From chat extraction

    # Soft delete
    deleted_at = Column(DateTime, nullable=True)

    # Indexes
    __table_args__ = (
        Index("ix_task_user_status", "user_id", "status"),
        Index("ix_task_user_priority", "user_id", "priority"),
        Index("ix_task_due_date", "user_id", "due_date"),
    )

    def __repr__(self) -> str:
        return f"<Task id={self.id} title={self.title} status={self.status}>"

    @property
    def is_active(self) -> bool:
        """Task is not deleted."""
        return self.deleted_at is None

    @property
    def is_completed(self) -> bool:
        """Task is done."""
        return self.status == TaskStatus.COMPLETED


class HabitCheckin(Base):
    """One day of a habit: done, or missed (written when the day ends without it)."""

    __tablename__ = "habit_checkins"

    id = Column(Uuid, primary_key=True, default=uuid4)
    task_id = Column(Uuid, nullable=False, index=True)
    user_id = Column(String(36), nullable=False, index=True)
    day = Column(Date, nullable=False)  # in the user's own timezone
    done = Column(Boolean, nullable=False)
    created_at = Column(
        DateTime,
        nullable=False,
        default=lambda: datetime.now(UTC).replace(tzinfo=None),
    )

    __table_args__ = (UniqueConstraint("task_id", "day", name="uq_habit_checkin_day"),)
