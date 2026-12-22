"""Tasks the user asks for in chat: add one, tick one off, or hear the list.

"Kal 5 baje Sahil ko call karna yaad dila dena", "rent wala task ho gaya", "aaj kya kya
karna hai" are carried out before Raghvi replies, so the reply says what really happened
("Added: Call Sahil, tomorrow 5 PM") instead of a guess. A time the user gave becomes a
reminder at that time; a day without a time gets a reminder that morning.

Gemini reads the request (see request_understanding); the parsers here are the fallback
when it can't be asked.
"""

import logging
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.task import OPEN_STATUSES, Task, TaskKind, TaskStatus

logger = logging.getLogger(__name__)

# A task given a day but no time is due, and reminded about, at this local time.
MORNING = time(9, 0)
# How many tasks a "what's on my list" reply names.
LIST_LIMIT = 8
PRIORITIES = ("low", "medium", "high", "urgent")


@dataclass
class TaskCommand:
    """``kind``: add, complete, reschedule, drop, view or needs_detail. ``task_kind`` is
    what is added: a one-off task, a daily habit or a goal."""

    kind: str
    title: str | None = None
    date: str | None = None  # "2026-12-23", "kal", "friday"
    time: str | None = None  # "5 pm", "5 baje", "17:00"
    priority: str = "medium"
    question: str | None = None  # needs_detail: what to ask
    view_date: str | None = None  # view: only this day
    task_kind: str = TaskKind.TASK


@dataclass
class Due:
    """When a task is due: ``at`` in the user's zone, and whether they gave a time."""

    at: datetime
    has_time: bool

    def utc(self) -> datetime:
        return self.at.astimezone(UTC).replace(tzinfo=None)

    def describe(self, now: datetime) -> str:
        days = (self.at.date() - now.date()).days
        named = {0: "today", 1: "tomorrow", -1: "yesterday"}
        if days in named:
            day = named[days]
        elif 1 < days < 7:
            day = self.at.strftime("%A")
        else:
            day = self.at.strftime("%a %d %b")
        if not self.has_time:
            return day
        hour = self.at.hour % 12 or 12
        minutes = f":{self.at.minute:02d}" if self.at.minute else ""
        return f"{day} {hour}{minutes} {'AM' if self.at.hour < 12 else 'PM'}"


class TaskTimeError(ValueError):
    """The day or time can't be used; ``question`` is what to ask the user."""

    def __init__(self, question: str):
        super().__init__(question)
        self.question = question


def resolve_due(date_text: str | None, time_text: str | None, now: datetime) -> Due | None:
    """The due moment for what the user said, in ``now``'s zone; None if they said neither.

    A time with no day is today while it is still ahead, otherwise tomorrow. "5 baje" is
    read the way meetings read it (8-11 morning, 12-7 afternoon/evening), and the reply
    names the time, so a misread is caught at once.
    """
    from app.services.meeting_time import (
        MeetingTimeError,
        resolve_meeting_date,
        resolve_meeting_time,
    )

    date_text, time_text = (date_text or "").strip(), (time_text or "").strip()
    if time_text and not any(ch.isdigit() for ch in time_text):
        # "morning" / "subah" / "evening" is no clock time: the day is what counts.
        time_text = ""
    if not date_text and not time_text:
        return None
    try:
        day = resolve_meeting_date(date_text, now.date()) if date_text else None
        clock = resolve_meeting_time(time_text) if time_text else None
    except MeetingTimeError as e:
        text = str(e)
        if "morning or the evening" in text:
            raise TaskTimeError(f"Ask whether {time_text} is in the morning or evening.") from e
        raise TaskTimeError(
            "Ask the user when it is due; the day or time they gave could not be read."
        ) from e
    if clock is None:
        return Due(datetime.combine(day, MORNING, tzinfo=now.tzinfo), has_time=False)
    if day is None:
        at = datetime.combine(now.date(), clock, tzinfo=now.tzinfo)
        if at <= now:
            at += timedelta(days=1)
        return Due(at, has_time=True)
    at = datetime.combine(day, clock, tzinfo=now.tzinfo)
    if at <= now:
        raise TaskTimeError("That time has already passed. Ask when it should be instead.")
    return Due(at, has_time=True)


# --- the parsers (when Gemini can't be asked) --------------------------------------------

_ADD = [
    re.compile(r"^(?:please\s+)?remind\s+me\s+(?:to\s+|that\s+|about\s+)?(?P<what>.+)$", re.I),
    re.compile(r"^(?:please\s+)?remember\s+to\s+(?P<what>.+)$", re.I),
    re.compile(
        r"^(?:please\s+)?(?:add|create|make|put)\s+(?:a\s+|an\s+)?(?:new\s+)?"
        r"(?:task|to-?do|reminder)\s*(?:to|for|:|-)?\s*(?P<what>.+)$",
        re.I,
    ),
    re.compile(r"^(?:add|put)\s+(?P<what>.+?)\s+(?:to|on|in)\s+my\s+(?:to-?do\s+)?list$", re.I),
    re.compile(
        r"^(?:ek\s+)?(?:task|to-?do|reminder)\s+(?:add|bana|daal|set|laga)\w*\s*"
        r"(?:karo|kar\s*do|do|dena|de)?\s*(?:ki|:|-)?\s*(?P<what>.+)$",
        re.I,
    ),
    re.compile(
        r"^(?P<what>.+?)\s+(?:ka|ki|ke\s+liye)?\s*(?:task|to-?do|reminder)\s+"
        r"(?:add|bana|daal|set|laga)\w*\s*(?:karo|kar\s*do|do|dena|de)?$",
        re.I,
    ),
    re.compile(
        r"^(?P<what>.+?)\s+(?:list|to-?do\s+list)\s+(?:me|mein|main)\s+(?:add|daal)\w*\s*"
        r"(?:karo|kar\s*do|do|dena|de)?$",
        re.I,
    ),
    re.compile(r"^(?:mujhe\s+)?yaad\s+dila\s*(?:dena|do|na|diyo)\s+(?:ki\s+)?(?P<what>.+)$", re.I),
    re.compile(
        r"^(?:mujhe\s+)?(?P<what>.+?)\s+(?:yaad\s+dila\s*(?:dena|do|na|diyo)|yaad\s+dilana)$",
        re.I,
    ),
]
_COMPLETE = [
    re.compile(
        r"^mark\s+(?:the\s+)?(?P<what>.+?)\s+(?:task\s+)?(?:as\s+)?(?:done|complete[d]?)$",
        re.I,
    ),
    re.compile(r"^(?:complete|finish|close)\s+(?:the\s+|my\s+)?task\s+(?P<what>.+)$", re.I),
    re.compile(
        r"^(?P<what>.+?)\s+(?:wala|wali|vala|vali|waala|waali)?\s*task\s+"
        r"(?:complete|done|khatam|poora|pura)\s*(?:kar\s*do|karo|ho\s*gaya|hai)?$",
        re.I,
    ),
    re.compile(
        r"^(?P<what>.+?)\s+(?:wala|wali|vala|vali|waala|waali)\s+task\s+"
        r"(?:ho\s*gaya|kar\s*diya|done)$",
        re.I,
    ),
]
_VIEW_LIST = re.compile(r"\b(?:tasks?|to-?dos?|to-?do\s+list|kaam)\b", re.I)
_VIEW_ASK = re.compile(
    r"\b(?:show|list|what|which|kya|kaun|kaunse|batao|bata|dikhao|dikha|pending)\b", re.I
)
_VIEW_MINE = re.compile(r"\b(?:my|mere|meri|mera|aaj|kal|pending)\b", re.I)
_VIEW_TODAY = re.compile(r"\baaj\s+(?:kya\s+)?(?:kya\s+)?karna\s+hai\b", re.I)
_HABIT = re.compile(
    r"\b(?:roz|rozana|roj|daily|har\s+(?:din|roz|subah|shaam|raat)|every\s+(?:day|morning|"
    r"evening|night)|each\s+day)\b",
    re.I,
)
_DROP = re.compile(
    r"^(?P<what>.+?)\s+(?:wala|wali|vala|vali|waala|waali)?\s*(?:task\s+)?"
    r"(?:hata\s*do|hatao|delete\s+kar\s*do|chhod\s*do|chod\s*do|cancel\s+kar\s*do|drop\s+kar\s*do)$",
    re.I,
)
_DROP_EN = re.compile(
    r"^(?:drop|remove|delete|cancel)\s+(?:the\s+|my\s+)?(?:task\s+)?(?P<what>.+)$", re.I
)
_MOVE = re.compile(
    r"^(?P<what>.+?)\s+(?:wala|wali|vala|vali|waala|waali)?\s*(?:task\s+)?(?P<when>.+?)\s+"
    r"(?:pe|par|ko|ke\s+liye)\s+(?:shift|move|rakh|daal|kar)\w*\s*(?:do|dena|karo|kar\s*do)?$",
    re.I,
)
_MOVE_EN = re.compile(
    r"^(?:move|shift|postpone|push|reschedule)\s+(?:the\s+|my\s+)?(?:task\s+)?(?P<what>.+?)"
    r"\s+(?:to|till|until)\s+(?P<when>.+)$",
    re.I,
)
_CALENDAR_WORDS = re.compile(r"\b(?:meeting|meet|event|call|appointment|calendar)\b", re.I)
_URGENT = re.compile(r"\b(?:urgent|asap|zaroori|jaruri|zaruri|important)\b", re.I)
_PERIOD_WORDS = re.compile(
    r"\b(?:subah|shaam|sham|raat|dopahar|morning|evening|night|afternoon)\b", re.I
)
_NOT_A_TITLE = {"karo", "kar do", "do", "dena", "de", "please", "hai", "na"}


def parse_task_command(text: str) -> TaskCommand | None:
    """A task request in ``text`` (Latin script), or None."""
    from app.services.meeting_time import find_date_phrase, find_time_phrase

    clean = " ".join(text.split()).strip(" .!?।")
    if not clean:
        return None
    for pattern in _COMPLETE:
        match = pattern.match(clean)
        if match:
            return TaskCommand(kind="complete", title=_strip(match.group("what")))
    for pattern in (_DROP, _DROP_EN):
        match = pattern.match(clean)
        if match and _strip(match.group("what")).lower() not in _NOT_A_TITLE:
            return TaskCommand(kind="drop", title=_strip(match.group("what")))
    for pattern in (_MOVE_EN, _MOVE):
        match = pattern.match(clean)
        if not match or _CALENDAR_WORDS.search(match.group("what")):
            # "Move my meeting to Friday" changes the calendar, not a task.
            continue
        when = match.group("when")
        day, clock = find_date_phrase(when), find_time_phrase(when)
        if day or clock:
            return TaskCommand(
                kind="reschedule",
                title=_strip(match.group("what")),
                date=day,
                time=_with_period(when, clock),
            )
    for pattern in _ADD:
        match = pattern.match(clean)
        if not match:
            continue
        what = match.group("what")
        day, said_clock = find_date_phrase(what), find_time_phrase(what)
        title = what
        for phrase in (day, said_clock):
            if phrase:
                # The phrase with the little word tying it on: "at 6 pm", "friday tak".
                title = re.sub(
                    rf"(?:\b(?:at|on|by|before)\s+)?{re.escape(phrase)}"
                    r"(?:\s+(?:ko|tak|se\s+pehle|pe|par)\b)?",
                    " ",
                    title,
                    flags=re.I,
                )
        habit = bool(_HABIT.search(what))
        if said_clock:
            title = _PERIOD_WORDS.sub(" ", title)
        if habit:
            title = _HABIT.sub(" ", title)
        title = _strip(_URGENT.sub(" ", title))
        priority = "high" if _URGENT.search(what) else "medium"
        clock = _with_period(what, said_clock)
        if not title or title.lower() in _NOT_A_TITLE:
            return TaskCommand(
                kind="needs_detail",
                question="Ask what the task or reminder should be.",
            )
        return TaskCommand(
            kind="add",
            title=title,
            date=None if habit else day,
            time=clock,
            priority=priority,
            task_kind=TaskKind.HABIT if habit else TaskKind.TASK,
        )
    if _VIEW_TODAY.search(clean):
        return TaskCommand(kind="view", view_date="aaj")
    if _VIEW_LIST.search(clean) and _VIEW_ASK.search(clean) and _VIEW_MINE.search(clean):
        lower = clean.lower()
        day = "aaj" if re.search(r"\b(?:aaj|today)\b", lower) else None
        return TaskCommand(kind="view", view_date=day)
    return None


def _with_period(text: str, clock: str | None) -> str | None:
    """'5 baje' said with 'subah'/'shaam' is a clear time: '5 am' / '5 pm'."""
    if not clock or not clock.lower().endswith("baje"):
        return clock
    lower = text.lower()
    number = clock.lower().removesuffix("baje").strip()
    if re.search(r"\b(?:subah|morning)\b", lower):
        return f"{number} am"
    if re.search(r"\b(?:shaam|sham|raat|dopahar|evening|night|afternoon)\b", lower):
        return f"{number} pm"
    return clock


def _strip(value: str) -> str:
    value = " ".join(value.split()).replace(" ,", ",")
    # Left over once "urgent"/"zaroori" is taken out: "Pay the bill, it's".
    value = re.sub(r"[,;]?\s*\b(?:it'?s|it\s+is|yeh|ye|hai)$", "", value, flags=re.I)
    value = value.strip(" ,.:;-\"'“”")
    value = re.sub(r"^(?:to|ki|that|about)\s+", "", value, flags=re.I)
    value = re.sub(r"\s+(?:ka|ki|ke|wala|wali|ko|please|plz|hai)$", "", value, flags=re.I)
    value = re.sub(r"\bkarne$", "karna", value, flags=re.I)
    return value[:1].upper() + value[1:] if value else value


# --- from Gemini's form ------------------------------------------------------------------


def from_form(u: Any) -> TaskCommand:
    """Gemini's task form (add / complete / reschedule / drop / view) as a TaskCommand."""
    title = " ".join((u.task or "").split()).strip(" \"'“”") or None
    if u.action == "view_tasks":
        return TaskCommand(kind="view", view_date=u.date)
    if u.action in ("complete_task", "reschedule_task", "drop_task"):
        kind = {"complete_task": "complete", "reschedule_task": "reschedule"}.get(u.action, "drop")
        if not title:
            return TaskCommand(kind="needs_detail", question="Ask which task they mean.")
        if kind == "reschedule" and not (u.date or u.time):
            return TaskCommand(
                kind="needs_detail", question=f'Ask when "{title}" should be done instead.'
            )
        return TaskCommand(kind=kind, title=title, date=u.date, time=u.time)
    if not title:
        return TaskCommand(kind="needs_detail", question="Ask what the task or reminder is.")
    priority = u.priority if u.priority in PRIORITIES else "medium"
    task_kind = u.task_kind if u.task_kind in (k.value for k in TaskKind) else TaskKind.TASK
    return TaskCommand(
        kind="add",
        title=title[:1].upper() + title[1:],
        date=None if task_kind == TaskKind.HABIT else u.date,
        time=u.time,
        priority=priority,
        task_kind=task_kind,
    )


# --- carrying it out ---------------------------------------------------------------------


def _words(text: str) -> list[str]:
    from app.services.command_text import sound_key

    return [k for k in (sound_key(w) for w in re.findall(r"[\w\u0900-\u097f]+", text)) if k]


_FILLER = {"task", "wala", "wali", "vala", "vali", "the", "my", "ka", "ki", "ke", "kaam"}


def best_match(query: str, tasks: list[Task]) -> list[Task]:
    """The pending tasks ``query`` most likely means: one when it is clear, several when it
    could be any of them, none when nothing fits. Matches by sound, so 'bil' finds 'Bill'
    and 'रेंट' finds 'Rent'."""
    from app.services.command_text import sound_key

    wanted = {k for k in _words(query) if k not in {sound_key(f) for f in _FILLER}}
    if not wanted:
        return []
    scored = []
    for task in tasks:
        have = set(_words(task.title))
        score = len(wanted & have) / len(wanted)
        if score >= 0.5:
            scored.append((score, task))
    if not scored:
        return []
    top = max(s for s, _ in scored)
    return [t for s, t in scored if s == top]


def _same_title(a: str, b: str) -> bool:
    return " ".join(a.casefold().split()) == " ".join(b.casefold().split())


async def pending_tasks(user_id: str, session: AsyncSession) -> list[Task]:
    """Open tasks, habits and goals, soonest first."""
    rows = await session.scalars(
        select(Task)
        .where(
            Task.user_id == str(user_id),
            Task.status.in_(OPEN_STATUSES),
            Task.deleted_at.is_(None),
        )
        .order_by(Task.due_date.is_(None), Task.due_date, Task.created_at)
    )
    return list(rows.all())


async def _recently_failed(user_id: str, session: AsyncSession) -> list[Task]:
    from app.services.task_lifecycle import RECENT

    since = datetime.now(UTC).replace(tzinfo=None) - RECENT * 2
    rows = await session.scalars(
        select(Task).where(
            Task.user_id == str(user_id),
            Task.status == TaskStatus.FAILED,
            Task.failed_at >= since,
            Task.deleted_at.is_(None),
        )
    )
    return list(rows.all())


async def remind_at(task: Task, due: Due, now: datetime, session: AsyncSession) -> bool:
    """One reminder when it is due (that morning when no time was given). False when the
    moment has already passed, so the reply doesn't promise one."""
    from app.models.reminder import ReminderType
    from app.services.reminder_service import ReminderService

    if due.at <= now:
        return False
    await ReminderService.create_reminder(
        task_id=task.id,
        user_id=task.user_id,
        reminder_time=due.utc(),
        reminder_type=ReminderType.CUSTOM,
        session=session,
    )
    return True


async def carry_out_task(
    command: TaskCommand, user_id: str, session: AsyncSession, timezone: str
) -> str:
    """Do what was asked and return the truth for the reply."""
    from app.services.meeting_time import get_timezone

    now = datetime.now(get_timezone(timezone))
    if command.kind == "needs_detail":
        return _needs(command.question or "Ask what the task is.")
    pending = await pending_tasks(user_id, session)
    if command.kind == "view":
        return await _list_context(pending, command.view_date, now, user_id, session)
    if command.kind == "complete":
        return await _complete(command, pending, user_id, session)
    if command.kind in ("reschedule", "drop"):
        # "Kal phir rakh do" right after Raghvi asked about a failed task: it is in reach.
        candidates = pending + await _recently_failed(user_id, session)
        if command.kind == "drop":
            return await _drop(command, candidates, session)
        return await _reschedule(command, candidates, session, now)
    return await _add(command, pending, user_id, session, now)


def _one(command: TaskCommand, tasks: list[Task], doing: str) -> Task | str:
    """The task ``command`` names, or the context saying why it can't be picked."""
    matches = best_match(command.title or "", tasks)
    if not matches:
        names = ", ".join(f'"{t.title}"' for t in tasks[:LIST_LIMIT]) or "none"
        return (
            "[TASK: NOT FOUND]\n"
            f'No task matches "{command.title}". Nothing was changed. Their open tasks: '
            f"{names}. Say you couldn't find it and ask which one they meant."
        )
    if len(matches) > 1:
        names = ", ".join(f'"{t.title}"' for t in matches[:LIST_LIMIT])
        return (
            "[TASK: WHICH ONE?]\n"
            f"Several tasks fit: {names}. Nothing was changed. Ask which one to {doing}."
        )
    return matches[0]


async def _add(
    command: TaskCommand, pending: list[Task], user_id: str, session: AsyncSession, now: datetime
) -> str:
    from app.services.task_lifecycle import GOAL_DEFAULT_DAYS
    from app.services.task_service import TaskService

    title = command.title or ""
    existing = next((t for t in pending if _same_title(t.title, title)), None)
    if existing is not None:
        return (
            "[TASK: ALREADY ON THE LIST]\n"
            f'"{existing.title}" is already on their list; nothing new was added. Say so '
            "briefly, in their language."
        )
    if command.task_kind == TaskKind.HABIT:
        return await _add_habit(command, user_id, session, now)

    try:
        due = resolve_due(command.date, command.time, now)
    except TaskTimeError as e:
        return _needs(e.question)
    defaulted = None
    if due is None:
        if command.task_kind == TaskKind.GOAL:
            # Every goal has a deadline; one not given is a week, and the reply says so.
            at = datetime.combine(now.date() + timedelta(days=GOAL_DEFAULT_DAYS), MORNING)
            due = Due(at.replace(tzinfo=now.tzinfo), has_time=False)
            defaulted = (
                f"They gave no deadline, so it is set to {GOAL_DEFAULT_DAYS} days from today. "
                "Say so and ask if another deadline suits them better."
            )
        else:
            # A one-off task with no day is for today.
            due = Due(datetime.combine(now.date(), MORNING, now.tzinfo), has_time=False)

    task = await TaskService.create_task(
        user_id=str(user_id),
        title=title,
        priority=command.priority,
        due_date=due.utc(),
        session=session,
        kind=command.task_kind,
    )
    reminded = await remind_at(task, due, now, session)
    await session.commit()
    logger.info(f"{command.task_kind} added from chat for user {user_id}: {task.id}")

    reminder = ""
    if reminded and due.has_time:
        reminder = " A reminder notification will come at that time."
    elif reminded:
        reminder = f" A reminder will come that morning at {MORNING.hour} AM."
    if command.task_kind == TaskKind.GOAL:
        what = f'Added a goal: "{task.title}". Deadline: {due.describe(now)}.{reminder}'
    else:
        what = (
            f'Added to their list for {due.describe(now)}: "{task.title}".{reminder} If it '
            "isn't done by the end of that day it will count as not done."
        )
    return (
        "[TASK: ADDED]\n"
        f"{what}\n"
        + (defaulted + "\n" if defaulted else "")
        + "Confirm it in one short line in their language, naming it and when. Don't ask "
        "follow-up questions unless something is unclear."
    )


async def _add_habit(
    command: TaskCommand, user_id: str, session: AsyncSession, now: datetime
) -> str:
    from app.services.meeting_time import MeetingTimeError, resolve_meeting_time
    from app.services.task_lifecycle import close_days
    from app.services.task_service import TaskService

    remind = None
    if command.time:
        try:
            clock = resolve_meeting_time(command.time)
        except MeetingTimeError:
            return _needs(f"Ask whether {command.time} is in the morning or evening.")
        remind = f"{clock.hour:02d}:{clock.minute:02d}"
    task = await TaskService.create_task(
        user_id=str(user_id),
        title=command.title or "",
        priority=command.priority,
        session=session,
        kind=TaskKind.HABIT,
        remind_time=remind,
    )
    await session.commit()
    if remind:
        # Today's reminder now, not at the next sweep.
        await close_days(session)
    when = f" A reminder will come every day at {_clock_label(remind)}." if remind else ""
    return (
        "[TASK: ADDED]\n"
        f'Added a daily habit: "{task.title}". Each day it is checked off on its own, and a '
        f"streak is kept.{when}\n"
        "Confirm it in one short, encouraging line in their language."
    )


def _clock_label(hhmm: str) -> str:
    hour, minute = (int(x) for x in hhmm.split(":"))
    shown = hour % 12 or 12
    return f"{shown}{f':{minute:02d}' if minute else ''} {'AM' if hour < 12 else 'PM'}"


async def _complete(
    command: TaskCommand, pending: list[Task], user_id: str, session: AsyncSession
) -> str:
    from app.services.task_service import TaskService

    picked = _one(command, pending, "mark done")
    if isinstance(picked, str):
        return picked
    await TaskService.complete_task(user_id=str(user_id), task_id=str(picked.id), session=session)
    await session.commit()
    if picked.kind == TaskKind.HABIT:
        return (
            "[TASK: COMPLETED]\n"
            f'Checked off today for the daily habit "{picked.title}". Confirm it in one '
            "short, warm line in their language."
        )
    return (
        "[TASK: COMPLETED]\n"
        f'Marked "{picked.title}" as done on their list. Confirm it in one short, warm line in '
        "their language."
    )


async def _reschedule(
    command: TaskCommand, tasks: list[Task], session: AsyncSession, now: datetime
) -> str:
    from app.services.task_lifecycle import MOVED_TOO_OFTEN

    picked = _one(command, tasks, "move")
    if isinstance(picked, str):
        return picked
    if picked.kind == TaskKind.HABIT:
        return _needs(
            f'"{picked.title}" is a daily habit, so it has no single day to move. Ask whether '
            "they want a different reminder time, or to stop the habit."
        )
    try:
        due = resolve_due(command.date, command.time, now)
    except TaskTimeError as e:
        return _needs(e.question)
    if due is None:
        return _needs(f'Ask when "{picked.title}" should be done instead.')
    was_failed = picked.status == TaskStatus.FAILED
    picked.due_date = due.utc()
    picked.status = TaskStatus.PENDING
    picked.failed_at = None
    picked.followed_up_at = None
    picked.reschedule_count = (picked.reschedule_count or 0) + 1
    reminded = await remind_at(picked, due, now, session)
    await session.commit()
    again = " It was marked not done; it is open again." if was_failed else ""
    reminder = " A reminder will come then." if reminded else ""
    tip = (
        f" It has now been moved {picked.reschedule_count} times: gently suggest breaking it "
        "into a smaller first step."
        if picked.reschedule_count > MOVED_TOO_OFTEN
        else ""
    )
    label = "deadline" if picked.kind == TaskKind.GOAL else "day"
    return (
        "[TASK: MOVED]\n"
        f'"{picked.title}" now has its {label} on {due.describe(now)}.{again}{reminder}{tip}\n'
        "Confirm it in one short line in their language."
    )


async def _drop(command: TaskCommand, tasks: list[Task], session: AsyncSession) -> str:
    picked = _one(command, tasks, "drop")
    if isinstance(picked, str):
        return picked
    picked.status = TaskStatus.ARCHIVED
    picked.followed_up_at = datetime.now(UTC).replace(tzinfo=None)
    await session.commit()
    what = "Stopped the daily habit" if picked.kind == TaskKind.HABIT else "Dropped"
    return (
        "[TASK: DROPPED]\n"
        f'{what} "{picked.title}"; it is off their list (kept in history). Confirm it in one '
        "short, kind line in their language, with no guilt."
    )


async def _list_context(
    pending: list[Task],
    view_date: str | None,
    now: datetime,
    user_id: str,
    session: AsyncSession,
) -> str:
    from app.services.meeting_time import MeetingTimeError, resolve_meeting_date
    from app.services.task_lifecycle import habit_states

    day: date | None = None
    if view_date:
        try:
            day = resolve_meeting_date(view_date, now.date())
        except MeetingTimeError:
            day = None
    target = day or now.date()

    def local(task: Task) -> datetime | None:
        if task.due_date is None:
            return None
        return task.due_date.replace(tzinfo=UTC).astimezone(now.tzinfo)

    def when(task: Task, with_day: bool) -> str:
        at = local(task)
        if at is None:
            return ""
        # A task given only a day is due at MORNING; it has no time of its own to name.
        due = Due(at, has_time=at.time().replace(second=0, microsecond=0) != MORNING)
        if with_day:
            return f" ({due.describe(now)})"
        return f" ({due.describe(now).split(' ', 1)[1]})" if due.has_time else ""

    def named(items: list[str]) -> str:
        extra = len(items) - LIST_LIMIT
        return ", ".join(items[:LIST_LIMIT]) + (f" (+{extra} more)" if extra > 0 else "")

    habits = [t for t in pending if t.kind == TaskKind.HABIT]
    goals = [t for t in pending if t.kind == TaskKind.GOAL]
    one_off = [t for t in pending if t.kind == TaskKind.TASK]
    states = await habit_states(habits, now.date(), session)

    for_day = [t for t in one_off if local(t) and local(t).date() == target]
    later = [t for t in one_off if local(t) and local(t).date() > target] if day is None else []
    # Its day is over but the day close hasn't run yet: still open, and late.
    late = [t for t in one_off if local(t) and local(t).date() < now.date()] if day is None else []
    undated = [t for t in one_off if local(t) is None] if day is None else []
    failed = await _recently_failed(user_id, session) if day is None else []

    label = "today" if target == now.date() else target.strftime("%A %d %b")
    lines = [f"[TASKS: THEIR LIST] (real data, {len(pending)} open in all)"]
    lines.append(
        f"Tasks for {label}: "
        + (named([f"{t.title}{when(t, False)}" for t in for_day]) if for_day else "nothing")
    )
    if habits and target == now.date():
        lines.append(
            "Daily habits: "
            + named(
                [
                    f"{h.title} ({'done today' if states[h.id].done_today else 'not yet today'}"
                    + (f", {states[h.id].streak}-day streak" if states[h.id].streak else "")
                    + ")"
                    for h in habits
                ]
            )
        )
    if goals and day is None:
        lines.append(
            "Goals: "
            + named(
                [
                    f"{g.title} (deadline {local(g):%d %b}"
                    + (
                        ", overdue"
                        if local(g) < now
                        else f", {(local(g).date() - now.date()).days} days left"
                    )
                    + ")"
                    if local(g)
                    else g.title
                    for g in goals
                ]
            )
        )
    if late:
        lines.append("Overdue: " + named([f"{t.title}{when(t, True)}" for t in late]))
    if failed:
        lines.append("Not done recently: " + named([f"{t.title}{when(t, True)}" for t in failed]))
    if later:
        lines.append("Coming up: " + named([f"{t.title}{when(t, True)}" for t in later]))
    if undated:
        lines.append("No date: " + named([t.title for t in undated]))
    lines.append(
        "Tell them this briefly and naturally in their language: today's tasks first, then "
        "habits, then goals. Name the tasks; don't read out every detail. Never add tasks that "
        "are not listed here."
    )
    return "\n".join(lines)


def _needs(question: str) -> str:
    return (
        "[TASK: NEEDS DETAIL]\n"
        f"{question}\n"
        "Nothing was added or changed yet. Ask exactly this, briefly; once they answer, you "
        "will add it."
    )


__all__ = [
    "Due",
    "TaskCommand",
    "TaskTimeError",
    "best_match",
    "carry_out_task",
    "from_form",
    "parse_task_command",
    "resolve_due",
]
