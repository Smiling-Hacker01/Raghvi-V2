"""Pydantic schemas for task operations."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class TaskCreateRequest(BaseModel):
    """Request to create a new task."""

    title: str = Field(
        ...,
        min_length=1,
        max_length=500,
        description="Task title",
        json_schema_extra={"example": "Learn Rust by end of Q1"},
    )
    description: str | None = Field(None, max_length=2000, description="Detailed task description")
    priority: str = Field("medium", description="Task priority: low, medium, high, urgent")
    due_date: datetime | None = Field(
        None,
        description="Deadline (ISO 8601). Left out: today for a task, a week for a goal; "
        "habits have none.",
    )
    tags: str | None = Field(None, description="Comma-separated tags")
    kind: Literal["task", "habit", "goal"] = Field(
        "task", description="task: one day; habit: every day; goal: has a deadline"
    )
    remind_time: str | None = Field(
        None,
        pattern=r"^([01]\d|2[0-3]):[0-5]\d$",
        description="Habits: daily reminder time, HH:MM in the user's time",
    )


class TaskResponse(BaseModel):
    """Response model for a task."""

    id: str
    title: str
    description: str | None
    status: str
    priority: str
    created_at: str
    updated_at: str
    due_date: str | None
    completed_at: str | None
    tags: str | None
    auto_extracted: bool
    kind: str = "task"
    failed_at: str | None = None
    remind_time: str | None = None
    reschedule_count: int = 0
    # Habits only: checked off today, and done days in a row.
    done_today: bool = False
    streak: int = 0


class TaskListResponse(BaseModel):
    """Response for listing tasks."""

    tasks: list[TaskResponse]
    total: int
    pending_count: int
    in_progress_count: int
    completed_count: int
    failed_count: int = 0


class TaskUpdateRequest(BaseModel):
    """Request to update a task."""

    title: str | None = None
    description: str | None = None
    status: str | None = None
    priority: str | None = None
    due_date: datetime | None = None
    tags: str | None = None


class TaskStatsResponse(BaseModel):
    """Task statistics."""

    total: int
    pending: int
    in_progress: int
    completed: int
    failed: int = 0
    overdue: int
