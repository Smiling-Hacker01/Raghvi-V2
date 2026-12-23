"""The life of a task, day by day, in the user's own timezone.

- A one-off task (kind "task") is for one day. When that day ends without it being done,
  it is FAILED.
- A habit is done every day. Each day is checked off on its own; a day that ends without
  a check-off is written down as missed. The streak is the run of done days up to today.
- A goal has a deadline. Past it, the goal is overdue (still open) until the user
  finishes it, gives it more time, or gives up on it.

When something slips, Raghvi asks about it once in the next chat (follow_up_context):
what got in the way, one practical tip, and the options (move it, drop it, more time).
"""

import logging
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from sqlalchemy import and_, distinct, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.task import OPEN_STATUSES, HabitCheckin, Task, TaskKind, TaskStatus

logger = logging.getLogger(__name__)

# A goal given no deadline gets this many days; the reply says so, so it can be changed.
GOAL_DEFAULT_DAYS = 7
# How many slipped things one check-in brings up.
CHECK_IN_MAX = 2
# Raghvi asks about the same overdue goal at most this often.
FOLLOW_UP_GAP = timedelta(days=3)
# Failed tasks and missed habit days older than this are not brought up any more.
RECENT = timedelta(days=3)
# A server asleep for days writes at most this many missed days per habit on waking.
MISS_CATCH_UP_DAYS = 7
# After this many moves, Raghvi suggests splitting the task or dropping it.
MOVED_TOO_OFTEN = 2


def _zone(timezone: str | None):
    from app.services.meeting_time import get_timezone

    return get_timezone(timezone)


def local(dt: datetime | None, tz) -> datetime | None:
    """A stored (naive UTC) time in the user's zone."""
    return dt.replace(tzinfo=UTC).astimezone(tz) if dt is not None else None


def naive_utc(dt: datetime) -> datetime:
    return dt.astimezone(UTC).replace(tzinfo=None)


def task_day(task: Task, tz) -> date | None:
    """The user's calendar day a task belongs to (its due day)."""
    due = local(task.due_date, tz)
    return due.date() if due else None


def default_due(kind: str, timezone: str | None, now: datetime | None = None) -> datetime | None:
    """The deadline of a task added without one (naive UTC): a one-off task is for today,
    a goal gets GOAL_DEFAULT_DAYS; a habit has none (each day is its own)."""
    if kind == TaskKind.HABIT:
        return None
    tz = _zone(timezone)
    today = (now or datetime.now(UTC)).astimezone(tz).date()
    days = GOAL_DEFAULT_DAYS if kind == TaskKind.GOAL else 0
    return naive_utc(datetime.combine(today + timedelta(days=days), time(9, 0), tz))


# --- habits ------------------------------------------------------------------------------


@dataclass
class HabitState:
    done_today: bool = False
    streak: int = 0
    missed_yesterday: bool = False


def streak_from(days_done: set[date], today: date) -> int:
    """Done days in a row, ending today (or yesterday, while today is still open)."""
    day = today if today in days_done else today - timedelta(days=1)
    count = 0
    while day in days_done:
        count += 1
        day -= timedelta(days=1)
    return count


async def habit_states(
    tasks: list[Task], today: date, session: AsyncSession
) -> dict[Any, HabitState]:
    """Today's state of each habit in ``tasks``."""
    habits = [t for t in tasks if t.kind == TaskKind.HABIT]
    if not habits:
        return {}
    rows = (
        await session.execute(
            select(HabitCheckin.task_id, HabitCheckin.day, HabitCheckin.done).where(
                HabitCheckin.task_id.in_([h.id for h in habits]),
                HabitCheckin.day >= today - timedelta(days=366),
            )
        )
    ).all()
    done: dict[Any, set[date]] = {h.id: set() for h in habits}
    missed: dict[Any, set[date]] = {h.id: set() for h in habits}
    for task_id, day, was_done in rows:
        (done if was_done else missed)[task_id].add(day)
    return {
        h.id: HabitState(
            done_today=today in done[h.id],
            streak=streak_from(done[h.id], today),
            missed_yesterday=(today - timedelta(days=1)) in missed[h.id],
        )
        for h in habits
    }


async def check_off_habit(task: Task, day: date, session: AsyncSession) -> bool:
    """Mark ``day`` of a habit done. False if it was already done that day."""
    row = await session.scalar(
        select(HabitCheckin).where(HabitCheckin.task_id == task.id, HabitCheckin.day == day)
    )
    if row is not None:
        if row.done:
            return False
        row.done = True  # a day written down as missed, then done after all
    else:
        session.add(HabitCheckin(task_id=task.id, user_id=task.user_id, day=day, done=True))
    task.updated_at = datetime.now(UTC).replace(tzinfo=None)
    await _cancel_unsent_reminders(task, session)
    await session.flush()
    return True


async def _cancel_unsent_reminders(task: Task, session: AsyncSession) -> None:
    """Done for today: today's reminder must not ring after all."""
    from sqlalchemy import delete

    from app.models.reminder import Reminder

    await session.execute(
        delete(Reminder).where(Reminder.task_id == task.id, Reminder.sent.is_(False))
    )


# --- the end of each day -----------------------------------------------------------------


async def close_days(session: AsyncSession, now: datetime | None = None) -> dict[str, int]:
    """Fail one-off tasks whose day has ended, write down missed habit days, and set
    today's habit reminders, for every user, each in their own timezone."""
    from app.models.user import User
    from app.services.calendar_service import user_timezone

    now = now or datetime.now(UTC)
    counts = {"failed": 0, "missed": 0, "reminders": 0}
    user_ids = (
        await session.scalars(
            select(distinct(Task.user_id)).where(
                Task.deleted_at.is_(None),
                Task.status.in_(OPEN_STATUSES),
                Task.kind.in_((TaskKind.TASK, TaskKind.HABIT)),
            )
        )
    ).all()
    for user_id in user_ids:
        try:
            user = await session.get(User, user_id)
            tz = _zone(user_timezone(user)) if user else _zone(None)
            got = await _close_user_days(user_id, now.astimezone(tz), session)
            for key, value in got.items():
                counts[key] += value
            await session.commit()
        except Exception:
            logger.exception(f"Closing the day failed for user {user_id}")
            await session.rollback()
    if any(counts.values()):
        logger.info(f"Day close: {counts}")
    return counts


async def _close_user_days(user_id: str, now_local: datetime, session: AsyncSession) -> dict:
    tz = now_local.tzinfo
    today = now_local.date()
    start_of_today = naive_utc(datetime.combine(today, time(0), tz))
    counts = {"failed": 0, "missed": 0, "reminders": 0}
    stamp = datetime.now(UTC).replace(tzinfo=None)

    # One-off tasks whose day is over.
    overdue_tasks = (
        await session.scalars(
            select(Task).where(
                Task.user_id == user_id,
                Task.deleted_at.is_(None),
                Task.kind == TaskKind.TASK,
                Task.status.in_(OPEN_STATUSES),
                Task.due_date.is_not(None),
                Task.due_date < start_of_today,
            )
        )
    ).all()
    for task in overdue_tasks:
        if task_day(task, tz) < today:
            task.status = TaskStatus.FAILED
            task.failed_at = stamp
            counts["failed"] += 1

    # Habit days that ended without a check-off.
    habits = (
        await session.scalars(
            select(Task).where(
                Task.user_id == user_id,
                Task.deleted_at.is_(None),
                Task.kind == TaskKind.HABIT,
                Task.status.in_(OPEN_STATUSES),
            )
        )
    ).all()
    for habit in habits:
        counts["missed"] += await _write_missed_days(habit, today, tz, session)
        if await _set_habit_reminder(habit, now_local, session):
            counts["reminders"] += 1
    return counts


async def _write_missed_days(habit: Task, today: date, tz, session: AsyncSession) -> int:
    started = local(habit.created_at, tz).date()
    first = max(started, today - timedelta(days=MISS_CATCH_UP_DAYS))
    if first >= today:
        return 0
    known = set(
        (
            await session.scalars(
                select(HabitCheckin.day).where(
                    HabitCheckin.task_id == habit.id, HabitCheckin.day >= first
                )
            )
        ).all()
    )
    written = 0
    day = first
    while day < today:
        if day not in known:
            session.add(HabitCheckin(task_id=habit.id, user_id=habit.user_id, day=day, done=False))
            written += 1
        day += timedelta(days=1)
    if written:
        await session.flush()
    return written


async def _set_habit_reminder(habit: Task, now_local: datetime, session: AsyncSession) -> bool:
    """Today's reminder for a habit with a time, unless it's done or already set."""
    from app.models.reminder import Reminder, ReminderType
    from app.services.reminder_service import ReminderService

    if not habit.remind_time:
        return False
    try:
        hour, minute = (int(x) for x in habit.remind_time.split(":"))
        at = datetime.combine(now_local.date(), time(hour, minute), now_local.tzinfo)
    except ValueError:
        return False
    if at <= now_local:
        return False
    when = naive_utc(at)
    exists = await session.scalar(
        select(Reminder.id).where(Reminder.task_id == habit.id, Reminder.reminder_time == when)
    )
    done = await session.scalar(
        select(HabitCheckin.id).where(
            HabitCheckin.task_id == habit.id,
            HabitCheckin.day == now_local.date(),
            HabitCheckin.done.is_(True),
        )
    )
    if exists or done:
        return False
    await ReminderService.create_reminder(
        task_id=habit.id,
        user_id=habit.user_id,
        reminder_time=when,
        reminder_type=ReminderType.CUSTOM,
        session=session,
    )
    return True


# --- asking about what slipped -----------------------------------------------------------


async def follow_up_context(
    user_id: str, session: AsyncSession, timezone: str, now: datetime | None = None
) -> str | None:
    """What slipped and hasn't been asked about yet, for Raghvi to bring up once, gently.

    Marks what it returns as asked, so the same thing isn't raised every message.
    """
    tz = _zone(timezone)
    now_local = (now or datetime.now(UTC)).astimezone(tz)
    today = now_local.date()
    stamp = naive_utc(now_local)
    recent = stamp - RECENT
    asked_lately = stamp - FOLLOW_UP_GAP

    candidates = (
        await session.scalars(
            select(Task)
            .where(
                Task.user_id == str(user_id),
                Task.deleted_at.is_(None),
                or_(
                    and_(
                        Task.status == TaskStatus.FAILED,
                        Task.failed_at >= recent,
                        Task.followed_up_at.is_(None),
                    ),
                    and_(
                        Task.kind == TaskKind.HABIT,
                        Task.status.in_(OPEN_STATUSES),
                        or_(Task.followed_up_at.is_(None), Task.followed_up_at < asked_lately),
                    ),
                    and_(
                        # Noticed in chat with a time nobody could ask about then.
                        Task.kind == TaskKind.HABIT,
                        Task.status.in_(OPEN_STATUSES),
                        Task.remind_time.is_(None),
                        Task.followed_up_at.is_(None),
                        Task.created_at >= recent,
                    ),
                    and_(
                        Task.kind == TaskKind.GOAL,
                        Task.status.in_(OPEN_STATUSES),
                        Task.due_date < stamp,
                        or_(Task.followed_up_at.is_(None), Task.followed_up_at < asked_lately),
                    ),
                ),
            )
            .order_by(Task.failed_at.desc(), Task.due_date)
        )
    ).all()
    habits = await habit_states(list(candidates), today, session)

    lines: list[str] = []
    for task in candidates:
        if len(lines) >= CHECK_IN_MAX:
            break
        moved = (
            f" It has been moved {task.reschedule_count} times already: suggest splitting it "
            "into a smaller first step, or dropping it."
            if task.reschedule_count >= MOVED_TOO_OFTEN
            else ""
        )
        if task.status == TaskStatus.FAILED:
            day = task_day(task, tz)
            when = "yesterday" if day == today - timedelta(days=1) else f"on {day:%a %d %b}"
            lines.append(
                f'- Task "{task.title}" was for {when} and was not done (marked failed). '
                f"Options: do it today or another day (reschedule), or drop it.{moved}"
            )
        elif (
            task.kind == TaskKind.HABIT
            and not task.remind_time
            and not task.followed_up_at
            and task.created_at >= recent
        ):
            lines.append(
                f'- Daily habit "{task.title}" was just added without a reminder time. Ask '
                "once at what time each day they'd like to be reminded."
            )
        elif task.kind == TaskKind.HABIT:
            state = habits.get(task.id)
            if not state or not state.missed_yesterday:
                continue
            lines.append(
                f'- Daily habit "{task.title}" was missed yesterday. Encourage restarting '
                "today; no guilt."
            )
        else:
            due = local(task.due_date, tz)
            lines.append(
                f'- Goal "{task.title}" passed its deadline ({due:%a %d %b}). Options: give it '
                f"more time (new deadline), mark it done if it is, or give up on it.{moved}"
            )
        task.followed_up_at = stamp

    if not lines:
        return None
    await session.commit()
    return (
        "[TASK CHECK-IN]\n"
        "Some of their tasks need a word. First answer what they said. Then, only if the moment "
        "fits (not if they are upset or busy with something else), ask about these once, "
        "briefly and kindly, in their language:\n"
        + "\n".join(lines)
        + "\nAsk what got in the way. If they say why, give ONE practical tip so it doesn't "
        "repeat (a smaller first step, an earlier reminder, a better time of day). Never "
        "lecture, nag or guilt-trip. Nothing has been changed yet: you change a task only "
        "when they tell you what to do with it."
    )
