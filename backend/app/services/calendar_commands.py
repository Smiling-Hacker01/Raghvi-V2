"""Recognise requests about existing calendar events and turn them into honest context
and a change the user must confirm.

Handled: viewing the calendar ("what's on my calendar tomorrow"), moving an event
("move my 3pm meeting with Rahul to 5pm"), cancelling one, and adding or removing
attendees ("add priya@x.com to the design review"). Creating a meeting stays with the
meeting flow in CommunicationService.

Rules:
- The event is looked up in Google Calendar; if it can't be pinned down to exactly one
  event, Raghvi asks instead of picking one.
- A person is invited only by an email address the user gave or one Raghvi has actually
  seen for that name; an unknown or ambiguous name is asked about.
- Nothing changes until the user confirms the card; the outcome comes from Google's reply.
"""

import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.meeting_time import (
    MeetingTimeError,
    find_date_phrase,
    find_time_phrase,
    format_meeting_start,
    get_timezone,
    resolve_meeting_date,
    resolve_meeting_time,
)

logger = logging.getLogger(__name__)

# Prompt context when the calendar couldn't be read at all.
CALENDAR_LOOKUP_FAILED = (
    "[CALENDAR: LOOKUP FAILED] Tell the user you couldn't check their calendar right now. "
    "Nothing in the calendar has changed. Do not guess what is on it."
)

CALENDAR_PREMIUM_REQUIRED = (
    "[CALENDAR: PREMIUM REQUIRED] Calendar access is part of the premium plan and the user's "
    "free trial has ended. Tell them they can upgrade under Settings, Premium. Do not describe "
    "any events and do not claim anything changed."
)

_EVENT = (
    r"(?:meetings?|meet|calls?|events?|appointments?|sync|standup|stand-up|interviews?|"
    r"catch\s*up|मीटिंग)"
)
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")

# Verbs that only ever mean moving an event, and ones that need a new time to mean it.
_STRONG_RESCHEDULE = re.compile(r"\b(?:re-?schedule|postpone|prepone)\w*", re.IGNORECASE)
_RESCHEDULE_VERB = re.compile(
    r"\b(?:re-?schedule|move|shift|postpone|push(?:\s+back)?|prepone|delay|bring\s+forward|"
    r"change\s+the\s+time\s+of|change|badal|badlo|khiska)\w*",
    re.IGNORECASE,
)
# Hindi word order puts the verb last: "Rahul wali meeting ko 5 baje kar do".
_HINDI_DO = re.compile(r"\s(?:kar\s*do|karo|kardo|kar\s*dijiye|kar\s*dena)$", re.IGNORECASE)
_NEW_TIME_SPLIT = re.compile(
    r"\s(?:to|ko|for|till|until|pe|par|ka\s+time|ka\s+samay)\s", re.IGNORECASE
)
_CANCEL_VERB = re.compile(
    r"\b(?:cancel|call\s+off|delete|remove|drop|radd|hata)\w*",
    re.IGNORECASE,
)
_ADD_PEOPLE = re.compile(
    rf"\b(?:add|invite|include)\s+(?P<people>.+?)\s+(?:to|in|into|on)\s+(?P<target>.*\b{_EVENT}\b.*)",
    re.IGNORECASE,
)
_ADD_PEOPLE_HI = re.compile(
    rf"^(?P<people>.+?)\s+ko\s+(?P<target>.*\b{_EVENT}\b.*?)\s+(?:mein|me|main)\s+"
    r"(?:add|invite|shamil|jod)",
    re.IGNORECASE,
)
# "send Rahul an invite for the meeting", "Rahul ko meeting ka invite bhej do"
_SEND_INVITE = re.compile(
    r"\b(?:send|forward)\s+(?P<people>.+?)\s+(?:an?\s+|the\s+)?(?:calendar\s+)?"
    rf"(?:invite|invitation)\s+(?:for|to)\s+(?P<target>.*\b{_EVENT}\b.*)",
    re.IGNORECASE,
)
_SEND_INVITE_HI = re.compile(
    rf"^(?P<people>.+?)\s+ko\s+(?P<target>.*\b{_EVENT}\b.*?)\s+(?:ka|ki|ke)\s+"
    r"(?:invite|invitation|link)\s+(?:bhej|bhejo|send|de|do)",
    re.IGNORECASE,
)
_REMOVE_PEOPLE = re.compile(
    rf"\b(?:remove|uninvite|drop|take)\s+(?P<people>.+?)\s+(?:from|off|out\s+of)\s+"
    rf"(?P<target>.*\b{_EVENT}\b.*)",
    re.IGNORECASE,
)
_REMOVE_PEOPLE_HI = re.compile(
    rf"^(?P<people>.+?)\s+ko\s+(?P<target>.*\b{_EVENT}\b.*?)\s+se\s+(?:hata|nikal|remove)",
    re.IGNORECASE,
)
_VIEW_ASK = re.compile(
    r"\b(?:what'?s|what\s+is|what\s+are|what|show|check|see|tell\s+me|read|list|any|"
    r"do\s+i\s+have|have\s+i\s+got|kya|kaun\s*si|kitni|batao|bata\s*do|dikhao)\b",
    re.IGNORECASE,
)
_VIEW_NOUN = re.compile(
    rf"\b(?:calendar|agenda|my\s+schedule|meetings|meeting\s+hai|meetings?\s+hain|"
    rf"(?:my|any)\s+{_EVENT})\b",
    re.IGNORECASE,
)
_CREATE = re.compile(r"\b(?:schedule|book|set\s*up|arrange|create|plan|rakh)\b", re.IGNORECASE)
_RELATIVE = re.compile(
    r"\bby\s+(?P<n>\d+|an?|one|half\s+an?)\s*(?P<unit>min(?:ute)?s?|h(?:ou)?rs?|hours?)\b",
    re.IGNORECASE,
)
_EARLIER = re.compile(r"\b(?:prepone|earlier|bring\s+forward|advance)\b", re.IGNORECASE)
_SPLIT_PEOPLE = re.compile(r"\s*(?:,|&|\band\b|\baur\b)\s*", re.IGNORECASE)
_TARGET_STOP = {
    "my", "the", "a", "an", "our", "this", "that", "it", "with", "for", "on", "at", "of",
    "about", "regarding", "next", "upcoming", "today", "tomorrow", "kal", "aaj", "parso",
    "wali", "wala", "ka", "ki", "ke", "ko", "se", "please", "all", "am", "pm", "baje",
    "day", "after", "s", "and", "to", "from", "in", "time", "kar", "karo", "kardo",
    "dijiye", "dena", "hai", "hain", "meri", "mera", "mere", "just", "also", "back",
}  # fmt: skip
_WEEKDAYS = {"monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"}


@dataclass
class EventTarget:
    """What the user said about which event they mean."""

    date: str | None = None
    time: str | None = None
    people: list[str] = field(default_factory=list)
    keywords: list[str] = field(default_factory=list)
    next_one: bool = False


@dataclass
class CalendarCommand:
    kind: str  # view | reschedule | cancel | add_attendees | remove_attendees
    target: EventTarget = field(default_factory=EventTarget)
    view_date: str | None = None
    view_days: int = 1
    new_date: str | None = None
    new_time: str | None = None
    shift_minutes: int | None = None
    people: list[str] = field(default_factory=list)


def _clean(text: str) -> str:
    text = re.sub(r"\s+", " ", text.strip(" .?!")).strip()
    # "Raghvi, ..." addresses her; it is not part of the command.
    return re.sub(r"^(?:hey\s+|hi\s+|ok\s+)?ragh(?:a)?vi\b[,!.]?\s*", "", text, flags=re.I)


def parse_target(text: str) -> EventTarget:
    low = text.lower()
    target = EventTarget(date=find_date_phrase(low), time=find_time_phrase(low))
    target.next_one = re.search(r"\b(?:next|upcoming|agli|agla)\b", low) is not None
    with_match = re.search(r"\bwith\s+(.+?)(?=\s+(?:on|at|about|tomorrow|today)\b|$)", low)
    hindi_who = re.search(r"\b(\w+)\s+(?:ke\s+saath|ke\s+sath|wali|wala)\b", low)
    if with_match:
        people = with_match.group(1)
        target.people = [
            p.strip() for p in _SPLIT_PEOPLE.split(people) if p.strip() not in _TARGET_STOP
        ]
        low = low.replace(with_match.group(0), " ")
    elif hindi_who and hindi_who.group(1) not in _TARGET_STOP:
        target.people = [hindi_who.group(1)]
        low = low.replace(hindi_who.group(0), " ")
    for phrase in (target.date, target.time):
        if phrase:
            low = low.replace(phrase, " ")
    low = re.sub(rf"\b{_EVENT}\b", " ", low)
    low = re.sub(r"'s\b", " ", low)
    target.keywords = [
        w
        for w in re.findall(r"[a-z0-9]+", low)
        if len(w) >= 3 and w not in _TARGET_STOP and w not in _WEEKDAYS and not w.isdigit()
    ]
    return target


def _split_people(text: str) -> list[str]:
    people = []
    for part in _SPLIT_PEOPLE.split(text):
        part = re.sub(r"^(?:also|the|mr|ms|mrs|dr)\.?\s+", "", part.strip(), flags=re.I)
        if part and part.lower() not in _TARGET_STOP:
            people.append(part)
    return people


def parse_calendar_command(text: str) -> CalendarCommand | None:
    """Recognise a request about existing calendar events, or None."""
    from app.services.command_text import romanize_command
    from app.services.device_commands import yields_to_memory_or_reminder

    text = _clean(romanize_command(text))
    if not text or yields_to_memory_or_reminder(text):
        return None
    low = text.lower()
    if re.search(r"\b(?:alarm|timer|whats\s?app)\b", low):
        return None  # the phone's clock and WhatsApp have their own handlers

    for pattern, kind in (
        (_REMOVE_PEOPLE, "remove_attendees"),
        (_REMOVE_PEOPLE_HI, "remove_attendees"),
        (_ADD_PEOPLE, "add_attendees"),
        (_ADD_PEOPLE_HI, "add_attendees"),
        (_SEND_INVITE, "add_attendees"),
        (_SEND_INVITE_HI, "add_attendees"),
    ):
        match = pattern.search(text)
        if match:
            people = _split_people(match.group("people"))
            if people:
                return CalendarCommand(
                    kind=kind, target=parse_target(match.group("target")), people=people
                )

    has_event = re.search(rf"\b{_EVENT}\b", low) is not None
    resched = _RESCHEDULE_VERB.search(text)
    if resched and (has_event or _STRONG_RESCHEDULE.search(text)):
        rest = text[: resched.start()] + " " + text[resched.end() :]
        command = _parse_reschedule(rest, earlier=_EARLIER.search(text) is not None)
        if command.new_time or command.new_date or command.shift_minutes is not None:
            return command
        if _STRONG_RESCHEDULE.search(text):
            return command  # "reschedule my call with Rahul": ask for the new time
    if has_event and _HINDI_DO.search(text):
        command = _parse_reschedule(_HINDI_DO.sub("", text), earlier=False)
        if command.new_time or command.new_date:
            return command

    creating = _CREATE.search(re.sub(r"\b(?:my|the)\s+schedule\b", " ", low))
    if has_event and _CANCEL_VERB.search(text) and not creating:
        return CalendarCommand(kind="cancel", target=parse_target(_CANCEL_VERB.sub(" ", text)))

    if _VIEW_NOUN.search(low) and _VIEW_ASK.search(low) and not creating:
        days = 7 if re.search(r"\b(?:this\s+week|week|upcoming|next\s+few\s+days)\b", low) else 1
        return CalendarCommand(kind="view", view_date=find_date_phrase(low), view_days=days)
    return None


def _parse_reschedule(rest: str, earlier: bool) -> CalendarCommand:
    """Parse a move request with its verb already removed."""
    command = CalendarCommand(kind="reschedule")
    relative = _RELATIVE.search(rest)
    if relative:
        amount = relative.group("n").lower()
        n = 0.5 if amount.startswith("half") else 1 if amount in ("a", "an", "one") else int(amount)
        minutes = int(n * (1 if relative.group("unit").lower().startswith("min") else 60))
        command.shift_minutes = -minutes if earlier else minutes
        command.target = parse_target(rest[: relative.start()])
        return command

    # Split "<which event> to <new time>" at the last "to/ko/for" whose right side has a
    # date or time, so "move my call with Rahul to 5pm" keeps Rahul in the target.
    for split in reversed(list(_NEW_TIME_SPLIT.finditer(rest))):
        new_part = rest[split.end() :]
        if find_time_phrase(new_part) or find_date_phrase(new_part):
            command.target = parse_target(rest[: split.start()])
            command.new_time = find_time_phrase(new_part)
            command.new_date = find_date_phrase(new_part)
            return command
    command.target = parse_target(rest)
    return command


# ---------------------------------------------------------------------------------------
# Resolution against Google Calendar
# ---------------------------------------------------------------------------------------


def _event_line(event: Any, tz_name: str) -> str:
    tz = get_timezone(tz_name)
    start, end = event.start.astimezone(tz), event.end.astimezone(tz)
    who = f" (with {', '.join(event.attendees[:4])})" if event.attendees else ""
    end_hour = end.strftime("%I").lstrip("0")
    return f"- {format_meeting_start(start)} to {end_hour}:{end:%M %p}: {event.title}{who}"


def _matches_person(event: Any, name: str) -> bool:
    name = name.lower().strip()
    if "@" in name:
        return name in (a.lower() for a in event.attendees)
    words = [w for w in re.split(r"\s+", name) if w]
    hay = [event.title.lower()] + [a.lower().split("@")[0] for a in event.attendees]
    return all(any(re.search(rf"\b{re.escape(w)}", h) for h in hay) for w in words)


def match_events(events: list[Any], target: EventTarget, tz_name: str) -> list[Any]:
    """The events that fit everything the user said about the one they mean."""
    tz = get_timezone(tz_name)
    wanted_time = None
    if target.time:
        try:
            wanted_time = resolve_meeting_time(target.time)
        except MeetingTimeError:
            wanted_time = None
    found = []
    for event in events:
        start = event.start.astimezone(tz)
        if wanted_time and (start.hour, start.minute) != (wanted_time.hour, wanted_time.minute):
            continue
        if not all(_matches_person(event, p) for p in target.people):
            continue
        if not all(k in event.title.lower() for k in target.keywords):
            continue
        found.append(event)
    if target.next_one and found:
        return [min(found, key=lambda e: e.start)]
    return found


def _window(day_text: str | None, days: int, tz_name: str) -> tuple[datetime, datetime]:
    tz = get_timezone(tz_name)
    now = datetime.now(tz)
    if not day_text:
        return now, now + timedelta(days=14 if days == 1 else days)
    day = resolve_meeting_date(day_text, now.date())
    start = datetime.combine(day, datetime.min.time(), tzinfo=tz)
    return max(start, now) if day == now.date() else start, start + timedelta(days=days)


async def find_contact_emails(
    name: str, user_id: str, session: AsyncSession, known: list[str]
) -> list[str]:
    """Email addresses Raghvi has actually seen for this name: senders of the user's synced
    emails and attendees of their calendar events. Never guessed."""
    from app.models.communication import CommunicationItem

    words = [w for w in name.lower().split() if w]
    if not words:
        return []
    rows = (
        await session.execute(
            select(CommunicationItem.sender_name, CommunicationItem.sender)
            .where(
                CommunicationItem.user_id == str(user_id),
                CommunicationItem.channel == "email",
                or_(
                    CommunicationItem.sender_name.ilike(f"%{words[0]}%"),
                    CommunicationItem.sender.ilike(f"%{words[0]}%"),
                ),
            )
            .limit(200)
        )
    ).all()
    candidates = {}
    for sender_name, sender in rows:
        email = _EMAIL.search(sender or "")
        hay = f"{sender_name or ''} {sender or ''}".lower()
        if email and all(re.search(rf"\b{re.escape(w)}", hay) for w in words):
            candidates.setdefault(email.group(0).lower(), email.group(0))
    for email in known:
        local = email.lower().split("@")[0]
        if all(re.search(rf"(?:^|[._-]){re.escape(w)}", local) for w in words):
            candidates.setdefault(email.lower(), email)
    return list(candidates.values())


@dataclass
class _Outcome:
    context: str
    proposal: dict | None = None


def _needs(problem: str) -> _Outcome:
    return _Outcome(
        f"[CALENDAR: NEEDS DETAIL] {problem}\n"
        "Nothing in the calendar has changed. Ask the user for what is missing. "
        "Do not say anything was moved, cancelled or sent."
    )


async def resolve_calendar_command(
    command: CalendarCommand, user_id: str, session: AsyncSession
) -> tuple[str, dict | None]:
    """Look the command up in Google Calendar. Returns (prompt context, action proposal)."""
    from app.services import calendar_service as cal
    from app.services.subscription_service import SubscriptionService

    if not await SubscriptionService.has_premium_access_by_id(str(user_id), session):
        return CALENDAR_PREMIUM_REQUIRED, None

    tz_name = await cal.timezone_for(str(user_id), session)
    _account, token = await cal.google_access(str(user_id), session)
    if not token:
        return (
            "[CALENDAR: NOT CONNECTED] No Google account with calendar access is connected. "
            "Tell the user to connect their Google account in Settings. Do not describe any "
            "events.",
            None,
        )
    try:
        if command.kind == "view":
            outcome = await _view(command, token, tz_name)
        else:
            outcome = await _change(command, str(user_id), token, tz_name, session)
    except cal.CalendarError as e:
        reauth = " Ask them to reconnect their Google account." if e.needs_reauth else ""
        return (
            f"[CALENDAR: LOOKUP FAILED] {e}.{reauth} Nothing in the calendar has changed. "
            "Do not guess what is on the calendar.",
            None,
        )
    except MeetingTimeError as e:
        outcome = _needs(str(e))
    return outcome.context, outcome.proposal


async def _view(command: CalendarCommand, token: str, tz_name: str) -> _Outcome:
    from app.services import calendar_service as cal

    day = command.view_date or ("today" if command.view_days == 1 else None)
    start, end = _window(day, command.view_days, tz_name)
    events = await cal.list_upcoming(token, start, end, limit=20)
    span = day or f"the next {command.view_days} days"
    if not events:
        return _Outcome(
            f"[CALENDAR: NO EVENTS] Google Calendar has no timed events for {span}. Say so plainly."
        )
    lines = "\n".join(_event_line(e, tz_name) for e in events)
    return _Outcome(
        f"[CALENDAR: EVENTS for {span}, from Google Calendar]\n{lines}\n"
        "Tell the user these events. Mention only these; all-day events are not listed."
    )


async def _change(
    command: CalendarCommand, user_id: str, token: str, tz_name: str, session: AsyncSession
) -> _Outcome:
    from app.services import calendar_service as cal
    from app.services.action_service import ActionService

    start, end = _window(command.target.date, 1, tz_name)
    events = await cal.list_upcoming(token, start, end, limit=50)
    matches = match_events(events, command.target, tz_name)
    if len(matches) != 1:
        if not matches:
            listed = "\n".join(_event_line(e, tz_name) for e in events[:6]) or "(none)"
            return _needs(
                "No calendar event matches what the user described. Upcoming events:\n"
                f"{listed}\nAsk which one they mean."
            )
        listed = "\n".join(_event_line(e, tz_name) for e in matches[:6])
        return _needs(f"Several events match:\n{listed}\nAsk which one they mean.")
    event = matches[0]
    tz = get_timezone(tz_name)
    old_when = format_meeting_start(event.start.astimezone(tz))
    params: dict[str, Any] = {
        "event_id": event.id,
        "title": event.title,
        "when": old_when,
        "timezone": tz_name,
    }

    if command.kind == "reschedule":
        new_start = _new_start(command, event, tz_name)
        new_when = format_meeting_start(new_start)
        params.update(new_start_at=new_start.isoformat(), new_when=new_when)
        action_type = "reschedule_meeting"
        description = f"Move '{event.title}' from {old_when} to {new_when}."
    elif command.kind == "cancel":
        action_type = "cancel_meeting"
        who = f" Google will email {len(event.attendees)} attendee(s)." if event.attendees else ""
        description = f"Cancel '{event.title}' on {old_when}.{who}"
    else:
        emails, problem = await _resolve_people(command, event, events, user_id, session)
        if problem:
            return _needs(problem)
        key = "add" if command.kind == "add_attendees" else "remove"
        params.update(add=[], remove=[])
        params[key] = emails
        action_type = "update_meeting_attendees"
        verb = "Invite" if key == "add" else "Remove"
        prep = "to" if key == "add" else "from"
        description = f"{verb} {', '.join(emails)} {prep} '{event.title}' on {old_when}."

    proposal = await ActionService.propose_action(
        user_id, action_type, params, description, session
    )
    return _Outcome(
        "[CALENDAR: CHANGE AWAITING CONFIRMATION]\n"
        f"Proposed: {description}\n"
        "Nothing has changed yet. Tell the user what will change and ask them to confirm "
        "on the card. Do not say it is done.",
        {
            "proposal_id": str(proposal.id),
            "action_type": action_type,
            "parameters": params,
            "description": description,
        },
    )


def _new_start(command: CalendarCommand, event: Any, tz_name: str) -> datetime:
    tz = get_timezone(tz_name)
    now = datetime.now(tz)
    current = event.start.astimezone(tz)
    if command.shift_minutes is not None:
        new_start = current + timedelta(minutes=command.shift_minutes)
    elif command.new_time or command.new_date:
        day = (
            resolve_meeting_date(command.new_date, now.date())
            if command.new_date
            else current.date()
        )
        clock = resolve_meeting_time(command.new_time) if command.new_time else current.timetz()
        new_start = datetime.combine(day, clock.replace(tzinfo=None), tzinfo=tz)
    else:
        raise MeetingTimeError(f"What time should '{event.title}' move to")
    if new_start <= now:
        raise MeetingTimeError("That new time has already passed")
    if new_start == current:
        raise MeetingTimeError(f"'{event.title}' is already at that time")
    return new_start


async def _resolve_people(
    command: CalendarCommand,
    event: Any,
    events: list[Any],
    user_id: str,
    session: AsyncSession,
) -> tuple[list[str], str | None]:
    emails: list[str] = []
    for person in command.people:
        direct = _EMAIL.search(person)
        if direct:
            emails.append(direct.group(0))
            continue
        if command.kind == "remove_attendees":
            found = [a for a in event.attendees if _matches_person_email(a, person)]
        else:
            known = sorted({a for e in events for a in e.attendees})
            found = await find_contact_emails(person, user_id, session, known)
        if not found:
            where = "on that event" if command.kind == "remove_attendees" else "for that name"
            return [], f"No email address is known {where}: '{person}'. Ask for the email."
        if len(found) > 1:
            return [], f"'{person}' could be {', '.join(found[:5])}. Ask which one."
        emails.append(found[0])
    return emails, None


def _matches_person_email(email: str, name: str) -> bool:
    local = email.lower().split("@")[0]
    return all(re.search(rf"(?:^|[._-]){re.escape(w)}", local) for w in name.lower().split())


def describe_calendar_outcome(action_type: str, status: str, params: dict[str, Any]) -> str:
    """One honest sentence set for what happened to a calendar change."""
    title = params.get("title") or "the event"
    if status == "failed":
        tail = " Reconnect your Google account." if params.get("requires_calendar_reauth") else ""
        return f"I couldn't change '{title}': {params.get('error') or 'unknown error'}.{tail}"
    if status != "executed":
        return f"Changes to '{title}' are waiting for your confirmation. Nothing changed yet."
    if action_type == "reschedule_meeting":
        return f"'{title}' now starts {params.get('new_when')}. Google emailed the attendees."
    if action_type == "cancel_meeting":
        return f"'{title}' on {params.get('when')} is cancelled. Google emailed the attendees."
    parts = []
    if params.get("added"):
        parts.append(f"Invited {', '.join(params['added'])} to '{title}'.")
    if params.get("removed"):
        parts.append(f"Removed {', '.join(params['removed'])} from '{title}'.")
    if params.get("unchanged"):
        parts.append(f"No change needed for {', '.join(params['unchanged'])}.")
    return " ".join(parts) or f"'{title}' didn't need any change."
