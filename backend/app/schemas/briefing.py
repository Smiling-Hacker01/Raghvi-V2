"""Briefing schemas."""

from pydantic import BaseModel, Field


class BriefingPreferences(BaseModel):
    # On unless the user turns it off.
    opt_in: bool = Field(default=True)
    quiet_hours_start: int = Field(default=22, ge=0, le=23)  # 10 PM
    quiet_hours_end: int = Field(default=7, ge=0, le=23)  # 7 AM
    # When the morning briefing is pushed, in the user's own time (HH:MM, 24-hour).
    morning_time: str = Field(default="08:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")


class BriefingResponse(BaseModel):
    date: str
    greeting: str
    summary: str
    pending_tasks_count: int
    overdue_tasks_count: int
    tasks: list[dict]
    # Today's calendar events still ahead ({"start": ISO time, "title": ...}), and whether
    # the calendar could be read: ok, not_connected, reconnect or failed.
    events: list[dict] = Field(default_factory=list)
    calendar: str = "not_connected"
    is_quiet_hours: bool = False
    opted_in: bool = True
