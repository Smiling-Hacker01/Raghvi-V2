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

from app.models.task import Task, TaskStatus

logger = logging.getLogger(__name__)

# A task given a day but no time is due, and reminded about, at this local time.
MORNING = time(9, 0)
# How many tasks a "what's on my list" reply names.
LIST_LIMIT = 8
PRIORITIES = ("low", "medium", "high", "urgent")


@dataclass
class TaskCommand:
    """``kind``: add, complete, view or needs_detail."""

    kind: str
    title: str | None = None
    date: str | None = None  # "2026-12-23", "kal", "friday"
    time: str | None = None  # "5 pm", "5 baje", "17:00"
    priority: str = "medium"
    question: str | None = None  # needs_detail: what to ask
    view_date: str | None = None  # view: only this day


@dataclass
class Due:
    """When a task is due: ``at`` in the user's zone, and whether they gave a time."""

    at: datetime
    has_time: bool

    def utc(self) -> datetime:
        return self.at.astimezone(UTC).replace(tzinfo=None)

    def describe(self, now: datetime) -> str:
        days = (self.at.date() - now.date()).days
        day = (
            "today"
            if days == 0
            else "tomorrow"
            if days == 1
            else self.at.strftime("%A")
            if 1 < days < 7
            else self.at.strftime("%a %d %b")
        )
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
        if said_clock:
            title = _PERIOD_WORDS.sub(" ", title)
        title = _strip(_URGENT.sub(" ", title))
        priority = "high" if _URGENT.search(what) else "medium"
        clock = _with_period(what, said_clock)
        if not title or title.lower() in _NOT_A_TITLE:
            return TaskCommand(
                kind="needs_detail",
                question="Ask what the task or reminder should be.",
            )
        return TaskCommand(kind="add", title=title, date=day, time=clock, priority=priority)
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
    """Gemini's add_task / complete_task / view_tasks form as a TaskCommand."""
    title = " ".join((u.task or "").split()).strip(" \"'“”") or None
    if u.action == "view_tasks":
        return TaskCommand(kind="view", view_date=u.date)
    if u.action == "complete_task":
        if not title:
            return TaskCommand(kind="needs_detail", question="Ask which task is done.")
        return TaskCommand(kind="complete", title=title)
    if not title:
        return TaskCommand(kind="needs_detail", question="Ask what the task or reminder is.")
    priority = u.priority if u.priority in PRIORITIES else "medium"
    return TaskCommand(
        kind="add",
        title=title[:1].upper() + title[1:],
        date=u.date,
        time=u.time,
        priority=priority,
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
    rows = await session.scalars(
        select(Task)
        .where(
            Task.user_id == str(user_id),
            Task.status != TaskStatus.COMPLETED,
            Task.deleted_at.is_(None),
        )
        .order_by(Task.due_date.is_(None), Task.due_date, Task.created_at)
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
        return _list_context(pending, command.view_date, now)
    if command.kind == "complete":
        return await _complete(command, pending, user_id, session)
    return await _add(command, pending, user_id, session, now)


async def _add(
    command: TaskCommand, pending: list[Task], user_id: str, session: AsyncSession, now: datetime
) -> str:
    from app.services.task_service import TaskService

    try:
        due = resolve_due(command.date, command.time, now)
    except TaskTimeError as e:
        return _needs(e.question)
    title = command.title or ""
    existing = next((t for t in pending if _same_title(t.title, title)), None)
    if existing is not None:
        return (
            "[TASK: ALREADY ON THE LIST]\n"
            f'"{existing.title}" is already on their task list; nothing new was added. Say '
            "so briefly, in their language."
        )
    task = await TaskService.create_task(
        user_id=str(user_id),
        title=title,
        priority=command.priority,
        due_date=due.utc() if due else None,
        session=session,
    )
    reminded = await remind_at(task, due, now, session) if due else False
    await session.commit()
    logger.info(f"Task added from chat for user {user_id}: {task.id}")
    when = f" Due: {due.describe(now)}." if due else " No due date."
    reminder = ""
    if reminded and due and due.has_time:
        reminder = " A reminder notification will come at that time."
    elif reminded:
        reminder = f" A reminder will come that morning at {MORNING.hour} AM."
    return (
        "[TASK: ADDED]\n"
        f'Added to their task list: "{task.title}".{when}{reminder}\n'
        "Confirm it in one short line in their language, naming the task and when. Don't "
        "ask follow-up questions unless something is unclear."
    )


async def _complete(
    command: TaskCommand, pending: list[Task], user_id: str, session: AsyncSession
) -> str:
    from app.services.task_service import TaskService

    matches = best_match(command.title or "", pending)
    if not matches:
        names = ", ".join(f'"{t.title}"' for t in pending[:LIST_LIMIT]) or "none"
        return (
            "[TASK: NOT FOUND]\n"
            f'No pending task matches "{command.title}". Nothing was changed. Their pending '
            f"tasks: {names}. Say you couldn't find it and ask which one they meant."
        )
    if len(matches) > 1:
        names = ", ".join(f'"{t.title}"' for t in matches[:LIST_LIMIT])
        return (
            "[TASK: WHICH ONE?]\n"
            f"Several pending tasks fit: {names}. Nothing was changed. Ask which one is done."
        )
    task = matches[0]
    await TaskService.complete_task(user_id=str(user_id), task_id=str(task.id), session=session)
    await session.commit()
    return (
        "[TASK: COMPLETED]\n"
        f'Marked "{task.title}" as done on their list. Confirm it in one short, warm line in '
        "their language."
    )


def _list_context(pending: list[Task], view_date: str | None, now: datetime) -> str:
    from app.services.meeting_time import MeetingTimeError, resolve_meeting_date

    day: date | None = None
    if view_date:
        try:
            day = resolve_meeting_date(view_date, now.date())
        except MeetingTimeError:
            day = None

    def local(task: Task) -> datetime | None:
        if task.due_date is None:
            return None
        return task.due_date.replace(tzinfo=UTC).astimezone(now.tzinfo)

    overdue, today, later, undated = [], [], [], []
    for task in pending:
        at = local(task)
        if at is None:
            undated.append(task)
        elif at.date() < now.date():
            overdue.append(task)
        elif at.date() == (day or now.date()):
            today.append(task)
        elif day is None:
            later.append(task)

    def when(task: Task, with_day: bool) -> str:
        at = local(task)
        if at is None:
            return ""
        # A task given only a day is due at MORNING; it has no time of its own to name.
        due = Due(at, has_time=at.time().replace(second=0, microsecond=0) != MORNING)
        if with_day:
            return f" ({due.describe(now)})"
        return f" ({due.describe(now).split(' ', 1)[1]})" if due.has_time else ""

    def named(tasks: list[Task], with_day: bool = False) -> str:
        parts = [f"{t.title}{when(t, with_day)}" for t in tasks[:LIST_LIMIT]]
        extra = len(tasks) - LIST_LIMIT
        return ", ".join(parts) + (f" (+{extra} more)" if extra > 0 else "")

    label = "today" if day is None or day == now.date() else day.strftime("%A %d %b")
    lines = [f"[TASKS: THEIR LIST] (real data, {len(pending)} pending in all)"]
    lines.append(f"Due {label}: {named(today) if today else 'nothing'}")
    if overdue:
        lines.append(f"Overdue: {named(overdue, with_day=True)}")
    if later:
        lines.append(f"Coming up: {named(later, with_day=True)}")
    if undated and day is None:
        lines.append(f"No due date: {named(undated)}")
    lines.append(
        "Tell them this briefly and naturally in their language; name the tasks, don't read "
        "out every detail. Never add tasks that are not listed here."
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
