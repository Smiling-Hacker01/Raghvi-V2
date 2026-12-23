"""Raghvi's daily briefing: what the user has on today, told in the morning on their phone
and the first time they open the chat that day.

Only real data goes in: events from their Google Calendar and tasks they have with Raghvi.
The text is built here from that data (not by a model), so nothing is invented. Times are
the user's own (their phone's timezone), not the server's.
"""

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.task import Task, TaskStatus
from app.models.user import User
from app.schemas.briefing import BriefingPreferences, BriefingResponse
from app.services.task_service import TaskService

logger = logging.getLogger(__name__)

DEFAULT_MORNING_TIME = "08:00"
# A briefing missed at its time (e.g. the server was asleep) is still sent this late.
CATCH_UP = timedelta(hours=4)
# How many items of each kind the text names; the rest are counted.
MAX_NAMED = 4

# Where the calendar part of the briefing came from.
CALENDAR_OK = "ok"
CALENDAR_NOT_CONNECTED = "not_connected"
CALENDAR_RECONNECT = "reconnect"
CALENDAR_FAILED = "failed"


@dataclass
class DayPlan:
    """What the user has on today, from their calendar and tasks."""

    events: list[tuple[datetime, str]] = field(default_factory=list)  # (local start, title)
    # One-off tasks for today: (local time if one was set, title).
    due_today: list[tuple[datetime | None, str]] = field(default_factory=list)
    overdue: list[str] = field(default_factory=list)  # still open, past their day/deadline
    missed: list[str] = field(default_factory=list)  # one-off tasks not done yesterday
    # Daily habits not yet done today whose time is still ahead (or that have no time),
    # named with their time: "Gym (6 PM)".
    habits: list[str] = field(default_factory=list)
    # Not done yet, but their time today has gone by: asked about, not announced.
    habits_passed: list[str] = field(default_factory=list)
    goals: list[tuple[str, int]] = field(default_factory=list)  # (title, days left)
    calendar: str = CALENDAR_NOT_CONNECTED

    @property
    def is_empty(self) -> bool:
        return not (
            self.events
            or self.due_today
            or self.overdue
            or self.missed
            or self.habits
            or self.habits_passed
            or self.goals
        )


# --- preferences --------------------------------------------------------------------------


def opted_in(prefs: dict[str, Any]) -> bool:
    """Briefings are on unless the user turned them off."""
    return bool(prefs.get("briefing_opt_in", True))


def morning_time(prefs: dict[str, Any]) -> time:
    raw = str(prefs.get("morning_time") or DEFAULT_MORNING_TIME)
    try:
        hour, minute = (int(x) for x in raw.split(":", 1))
        return time(hour % 24, minute % 60)
    except ValueError:
        return time(8, 0)


def is_due(prefs: dict[str, Any], now_local: datetime) -> bool:
    """Time to push today's briefing: on, past their morning time (within the catch-up
    window), and not already sent today.

    Quiet hours hold back a late catch-up, but not a time the user picked inside them:
    choosing 6:30 AM is asking for it at 6:30.
    """
    if not opted_in(prefs):
        return False
    if prefs.get("briefing_last_sent") == now_local.date().isoformat():
        return False
    chosen = morning_time(prefs)
    quiet_start, quiet_end = prefs.get("quiet_hours_start", 22), prefs.get("quiet_hours_end", 7)
    if BriefingService.is_in_quiet_hours(
        now_local.hour, quiet_start, quiet_end
    ) and not BriefingService.is_in_quiet_hours(chosen.hour, quiet_start, quiet_end):
        return False
    at = datetime.combine(now_local.date(), chosen, tzinfo=now_local.tzinfo)
    return at <= now_local < at + CATCH_UP


# --- the words ----------------------------------------------------------------------------


def _clock(dt: datetime) -> str:
    """ "10 AM", "4:30 PM"."""
    hour = dt.hour % 12 or 12
    minutes = f":{dt.minute:02d}" if dt.minute else ""
    return f"{hour}{minutes} {'AM' if dt.hour < 12 else 'PM'}"


def _named(items: list[str]) -> str:
    shown = ", ".join(items[:MAX_NAMED])
    extra = len(items) - MAX_NAMED
    return f"{shown} (+{extra} aur)" if extra > 0 else shown


def greeting(name: str | None, now_local: datetime) -> str:
    part = (
        "Good morning"
        if 4 <= now_local.hour < 12
        else "Good afternoon"
        if now_local.hour < 17
        else "Good evening"
    )
    return f"{part}, {name}!" if name else f"{part}!"


def compose(plan: DayPlan) -> str:
    """The briefing in Raghvi's words (Hinglish), from the plan alone."""
    lines: list[str] = []
    if plan.events:
        n = len(plan.events)
        what = "1 cheez hai" if n == 1 else f"{n} cheezein hain"
        lines.append(
            f"Aaj calendar par {what}: "
            + _named([f"{_clock(start)} {title}" for start, title in plan.events])
            + "."
        )
    if plan.due_today:
        tasks = [f"{title} ({_clock(due)})" if due else title for due, title in plan.due_today]
        lines.append("Aaj ke kaam: " + _named(tasks) + ".")
    if plan.habits:
        lines.append("Aaj ki aadatein: " + _named(plan.habits) + ".")
    if plan.habits_passed:
        # Told late in the day, "subah 5 baje uthna" is a question, not a plan.
        lines.append(
            "Inka time nikal gaya, ho gaye hon to bata dena, tick kar dungi: "
            + _named(plan.habits_passed)
            + "."
        )
    if plan.goals:
        goals = [
            f"{title} ({'aaj deadline' if days == 0 else f'{days} din baaki'})"
            for title, days in plan.goals
        ]
        lines.append("Goals: " + _named(goals) + ".")
    if plan.missed:
        lines.append("Kal reh gaye: " + _named(plan.missed) + ".")
    if plan.overdue:
        lines.append("Pichhle pending: " + _named(plan.overdue) + ".")
    if plan.is_empty:
        lines.append(
            "Aaj koi meeting ya pending kaam nahi hai. Kuch plan karna ho to batao!"
            if plan.calendar == CALENDAR_OK
            else "Aaj mere paas tumhara koi pending kaam nahi hai."
        )
    if plan.calendar == CALENDAR_NOT_CONNECTED:
        lines.append(
            "Google account connect kar doge (Settings → Connected accounts) to meetings bhi "
            "bata dungi."
        )
    elif plan.calendar == CALENDAR_RECONNECT:
        lines.append(
            "Calendar dekhne ke liye Google account dobara connect karna hoga "
            "(Settings → Connected accounts)."
        )
    elif plan.calendar == CALENDAR_FAILED:
        lines.append("Calendar abhi check nahi ho paaya, meetings isme nahi hain.")
    return " ".join(lines)


# --- the data -----------------------------------------------------------------------------


def _zone(user: User) -> ZoneInfo:
    from app.services.calendar_service import user_timezone

    return ZoneInfo(user_timezone(user))


def _naive_utc(dt: datetime) -> datetime:
    return dt.astimezone(UTC).replace(tzinfo=None)


async def _calendar_events(
    user: User, session: AsyncSession, start: datetime, end: datetime
) -> tuple[list[tuple[datetime, str]], str]:
    from app.services.calendar_service import CalendarError, google_access, list_upcoming

    account, token = await google_access(str(user.id), session)
    if account is None:
        return [], CALENDAR_NOT_CONNECTED
    if account.needs_reauth or not token:
        return [], CALENDAR_RECONNECT
    try:
        events = await list_upcoming(token, start, end, limit=20)
    except CalendarError as e:
        logger.warning(f"Briefing couldn't read the calendar for user {user.id}: {e}")
        return [], CALENDAR_RECONNECT if e.needs_reauth else CALENDAR_FAILED
    zone = start.tzinfo
    return [(e.start.astimezone(zone), e.title or "Event") for e in events], CALENDAR_OK


def _add_habit(plan: DayPlan, habit: Task, now_local: datetime) -> None:
    """A habit not yet done today goes ahead or, once its time has passed, to the ones
    to ask about."""
    try:
        hour, minute = (int(x) for x in (habit.remind_time or "").split(":"))
        at = datetime.combine(now_local.date(), time(hour, minute), now_local.tzinfo)
    except ValueError:
        plan.habits.append(habit.title)
        return
    named = f"{habit.title} ({_clock(at)})"
    (plan.habits_passed if at <= now_local else plan.habits).append(named)


async def day_plan(user: User, session: AsyncSession, now_local: datetime) -> DayPlan:
    """What is still ahead today, and what is overdue, in the user's own time."""
    day_end = datetime.combine(now_local.date() + timedelta(days=1), time(0), now_local.tzinfo)
    plan = DayPlan()
    plan.events, plan.calendar = await _calendar_events(user, session, now_local, day_end)

    from app.models.task import OPEN_STATUSES, TaskKind
    from app.services.task_lifecycle import RECENT, habit_states

    tz = now_local.tzinfo
    today = now_local.date()
    open_tasks = (
        await session.scalars(
            select(Task)
            .where(
                and_(
                    Task.user_id == str(user.id),
                    Task.deleted_at.is_(None),
                    Task.status.in_(OPEN_STATUSES),
                )
            )
            .order_by(Task.due_date)
        )
    ).all()
    now_utc = _naive_utc(now_local)
    states = await habit_states(list(open_tasks), today, session)
    goals: list[tuple[datetime, str]] = []
    for task in open_tasks:
        if task.kind == TaskKind.HABIT:
            if not states[task.id].done_today:
                _add_habit(plan, task, now_local)
            continue
        if task.due_date is None:
            continue
        due = task.due_date.replace(tzinfo=UTC).astimezone(tz)
        if task.kind == TaskKind.GOAL:
            if task.due_date < now_utc:
                plan.overdue.append(task.title)
            else:
                goals.append((due, task.title))
        elif due.date() < today:
            plan.overdue.append(task.title)
        elif due.date() == today:
            # A task given only a day is due at 9 AM, with no time of its own to name.
            has_time = (due.hour, due.minute) != (9, 0)
            plan.due_today.append((due if has_time else None, task.title))
    plan.goals = [(title, (due.date() - today).days) for due, title in goals[:3]]

    since = now_utc - RECENT
    yesterday = today - timedelta(days=1)
    failed = (
        await session.scalars(
            select(Task).where(
                Task.user_id == str(user.id),
                Task.deleted_at.is_(None),
                Task.status == TaskStatus.FAILED,
                Task.failed_at >= since,
            )
        )
    ).all()
    plan.missed = [
        t.title
        for t in failed
        if t.due_date and t.due_date.replace(tzinfo=UTC).astimezone(tz).date() == yesterday
    ]
    return plan


class BriefingService:
    """Builds and delivers the daily briefing."""

    @staticmethod
    def is_in_quiet_hours(current_hour: int, quiet_start: int = 22, quiet_end: int = 7) -> bool:
        """Whether ``current_hour`` falls in the quiet hours (which may span midnight)."""
        if quiet_start > quiet_end:
            return current_hour >= quiet_start or current_hour < quiet_end
        return quiet_start <= current_hour < quiet_end

    @staticmethod
    def local_now(user: User, current_dt: datetime | None = None) -> datetime:
        return (current_dt or datetime.now(UTC)).astimezone(_zone(user))

    @staticmethod
    async def get_daily_briefing(
        user: User,
        session: AsyncSession,
        current_dt: datetime | None = None,
    ) -> BriefingResponse:
        """Today's briefing for ``user`` at ``current_dt`` (now by default)."""
        now_local = BriefingService.local_now(user, current_dt)
        prefs = user.preferences or {}
        name = (user.name or user.username or "").split(" ")[0] or None
        quiet = BriefingService.is_in_quiet_hours(
            now_local.hour, prefs.get("quiet_hours_start", 22), prefs.get("quiet_hours_end", 7)
        )
        hello = greeting(name, now_local)
        if not opted_in(prefs):
            return BriefingResponse(
                date=now_local.date().isoformat(),
                greeting=hello,
                summary="Daily briefings are off. Turn them on in Settings anytime.",
                pending_tasks_count=0,
                overdue_tasks_count=0,
                tasks=[],
                is_quiet_hours=quiet,
                opted_in=False,
            )

        plan = await day_plan(user, session, now_local)
        pending = await TaskService.get_active_tasks(str(user.id), "pending", session)
        return BriefingResponse(
            date=now_local.date().isoformat(),
            greeting=hello,
            summary=compose(plan),
            pending_tasks_count=len(pending),
            overdue_tasks_count=len(plan.overdue),
            tasks=[
                {
                    "id": str(t.id),
                    "title": t.title,
                    "priority": t.priority,
                    "due_date": t.due_date.isoformat() if t.due_date else None,
                }
                for t in pending[:10]
            ],
            events=[{"start": start.isoformat(), "title": title} for start, title in plan.events],
            calendar=plan.calendar,
            is_quiet_hours=quiet,
            opted_in=True,
        )

    @staticmethod
    async def mark(user: User, key: str, day: str, session: AsyncSession) -> None:
        """Record that today's briefing went out by ``key`` (push or chat)."""
        prefs = dict(user.preferences or {})
        prefs[key] = day
        user.preferences = prefs
        await session.commit()

    @staticmethod
    async def update_preferences(
        user: User,
        prefs: BriefingPreferences,
        session: AsyncSession,
    ) -> BriefingPreferences:
        """Update briefing opt-in, quiet hours and morning time."""
        current_prefs = dict(user.preferences or {})
        current_prefs["briefing_opt_in"] = prefs.opt_in
        current_prefs["quiet_hours_start"] = prefs.quiet_hours_start
        current_prefs["quiet_hours_end"] = prefs.quiet_hours_end
        current_prefs["morning_time"] = prefs.morning_time
        user.preferences = current_prefs
        await session.commit()
        return prefs
