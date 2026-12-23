"""What a chat turn asks Raghvi to do, and doing it: one path for every chat endpoint.

1. ``understand_turn`` works out the request. Gemini reads the message with the last few
   turns (``request_understanding``); when Gemini is unavailable the pattern parsers are
   used, so chat keeps working. The result says what Raghvi will look at, so the app can
   show it ("Checking your mail") while she looks.
2. ``carry_out`` does it with the existing, tested code: phone actions, calendar lookups
   and change cards, WhatsApp drafts, the inbox, meeting cards, remember/forget. It
   returns the facts for the reply (a private context block) and any action card.

Gemini's form is never trusted blindly: names, message words and addresses must come
from the user, dates and times are resolved by code, and a meeting link is looked up in
what Raghvi really created or in Google Calendar.
"""

import logging
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

# Turns older than this are not part of the request being made now.
CONVERSATION_WINDOW = timedelta(minutes=30)
CONVERSATION_TURNS = 8
RECENT_MEETING_DAYS = 14

CHECKING_MAIL = "Checking your mail"
CHECKING_CALENDAR = "Checking your calendar"
FINDING_LINK = "Finding the meeting link"


@dataclass
class TurnRequest:
    """``kind``: none, device, calendar, whatsapp, meeting_link, comm, memory, task or
    unsupported."""

    kind: str = "none"
    payload: Any = None
    status: str | None = None
    understood_by: str = "none"  # "gemini" or "parsers"
    # A remember/forget request the parsers found beside a command; both are done.
    memory: Any = None


@dataclass
class TurnOutcome:
    context: str | None = None
    action: dict[str, Any] | None = None
    memory: Any = None  # MemoryCommandResult
    # Raghvi acted on the request this turn (a WhatsApp card, an email check, an alarm):
    # it is done or on screen, so it must not also be saved as a task for later.
    handled: bool = False


@dataclass
class MeetingLinkRequest:
    contact: str
    own_words: str | None
    hint: str | None


# --- understanding -----------------------------------------------------------------------


async def understand_turn(
    message: str, user_id: str, session: AsyncSession, timezone: str
) -> TurnRequest:
    """The request in this turn's message (possibly completing an earlier one)."""
    from app.services.request_understanding import understand_request

    try:
        conversation = await recent_conversation(user_id, session)
        meetings = await recent_meetings(user_id, session, timezone)
        open_tasks = await open_task_titles(user_id, session, timezone)
    except Exception:
        logger.exception("Couldn't load the conversation for understanding; using parsers")
        return await _from_parsers(message, user_id, session)
    if not conversation or conversation[-1] != {"role": "user", "content": message}:
        conversation.append({"role": "user", "content": message})

    now = datetime.now(_zone(timezone))
    understood = await understand_request(
        conversation, now, timezone, [m["label"] for m in meetings], open_tasks
    )
    if understood is None:
        return await _from_parsers(message, user_id, session)
    user_words = [t["content"] for t in conversation if t["role"] == "user"]
    request = from_understanding(understood, user_words)
    request.understood_by = "gemini"
    logger.info(f"Understood turn for user {user_id}: {understood.action} -> {request.kind}")
    return request


def _zone(timezone: str):
    from app.services.meeting_time import get_timezone

    return get_timezone(timezone)


async def recent_conversation(user_id: str, session: AsyncSession) -> list[dict[str, str]]:
    """The user's last few turns (both sides) within the window, oldest first."""
    from app.models.conversation import Conversation
    from app.models.message import Message

    since = datetime.now(UTC).replace(tzinfo=None) - CONVERSATION_WINDOW
    rows = (
        await session.execute(
            select(Message.role, Message.content)
            .join(Conversation, Conversation.id == Message.conversation_id)
            .where(Conversation.user_id == str(user_id), Message.created_at >= since)
            .order_by(Message.created_at.desc())
            .limit(CONVERSATION_TURNS)
        )
    ).all()
    return [{"role": r[0], "content": r[1]} for r in reversed(rows)]


async def open_task_titles(user_id: str, session: AsyncSession, timezone: str) -> list[str]:
    """Titles of the open tasks and the habits not yet ticked today, so "gym gaya tha"
    can be read as ticking off the gym habit."""
    from app.models.task import TaskKind
    from app.services.task_commands import pending_tasks
    from app.services.task_lifecycle import habit_states

    tasks = await pending_tasks(user_id, session)
    today = datetime.now(_zone(timezone)).date()
    states = await habit_states(tasks, today, session)
    titles = []
    for task in tasks:
        if task.kind == TaskKind.HABIT:
            if states[task.id].done_today:
                continue
            titles.append(f"{task.title} (daily habit)")
        else:
            titles.append(task.title)
    return titles


async def recent_meetings(
    user_id: str, session: AsyncSession, timezone: str
) -> list[dict[str, Any]]:
    """Meetings Raghvi created lately that have a video link, newest first."""
    from app.models.action import ActionProposal

    since = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=RECENT_MEETING_DAYS)
    proposals = (
        await session.scalars(
            select(ActionProposal)
            .where(
                ActionProposal.user_id == str(user_id),
                ActionProposal.action_type == "schedule_meeting",
                ActionProposal.status == "executed",
                ActionProposal.created_at >= since,
            )
            .order_by(ActionProposal.created_at.desc())
            .limit(5)
        )
    ).all()
    found = []
    for p in proposals:
        params = p.parameters or {}
        if not params.get("meet_link"):
            continue
        title = params.get("title") or "Meeting"
        when = params.get("when") or ""
        people = ", ".join(params.get("attendees") or [])
        label = " · ".join(x for x in (title, when, people) if x)
        found.append({"label": label, "link": params["meet_link"], "title": title})
    return found


async def _from_parsers(message: str, user_id: str, session: AsyncSession) -> TurnRequest:
    """The pattern parsers, in their tested order, when Gemini can't be asked."""
    from app.services.calendar_commands import parse_calendar_command
    from app.services.command_text import command_text_for
    from app.services.communication_service import CommunicationService
    from app.services.device_commands import parse_device_command
    from app.services.memory.commands import parse_memory_command
    from app.services.phone_commands import parse_phone_command
    from app.services.task_commands import parse_task_command
    from app.services.whatsapp_commands import WhatsAppCommand, parse_whatsapp_command

    memory = parse_memory_command(message)
    # A short answer to Raghvi's question ("subah", "kal 4 baje") completes the request.
    text = await command_text_for(message, user_id, session)
    link = parse_meeting_link_request(text)
    if link:
        if not link.contact:
            ask = WhatsAppCommand(
                kind="needs_detail",
                question="The user wants to share a meeting link on WhatsApp but did not say "
                "with whom. Ask who it should go to.",
            )
            return TurnRequest("whatsapp", ask, None, "parsers", memory)
        return TurnRequest("meeting_link", link, FINDING_LINK, "parsers", memory)
    device = parse_device_command(text)
    if device:
        return TurnRequest("device", device, None, "parsers", memory)
    calendar = parse_calendar_command(text)
    if calendar:
        return TurnRequest("calendar", calendar, CHECKING_CALENDAR, "parsers", memory)
    # Before tasks and WhatsApp: "Adarsh ko call karo" is a call now (a call later is a
    # task, which this leaves alone), and "WhatsApp kholo" opens the app, not a chat.
    phone = parse_phone_command(text)
    if phone:
        return TurnRequest("device", phone, None, "parsers", memory)
    # After the calendar ("reschedule my meeting" is a calendar change), before WhatsApp
    # ("Sahil ko message karne ka reminder laga do" is a task, not a send).
    task = parse_task_command(text)
    if task:
        return TurnRequest("task", task, None, "parsers", memory)
    whatsapp = parse_whatsapp_command(text)
    if whatsapp:
        return TurnRequest("whatsapp", whatsapp, None, "parsers", memory)
    intent = CommunicationService.parse_communication_intent(text)
    if intent:
        return TurnRequest("comm", intent, _comm_status(intent), "parsers", memory)
    if memory:
        return TurnRequest("memory", memory, None, "parsers")
    return TurnRequest(understood_by="parsers")


_LINK_SHARE = re.compile(r"\blinks?\b", re.IGNORECASE)
_LINK_MEETING = re.compile(r"\b(?:meeting|meet|call|event)\b", re.IGNORECASE)
_LINK_SEND = re.compile(
    r"\b(?:whatsapp|wa|send|share|forward|bhej\w*|bhejo|de\s*do|dedo)\b", re.IGNORECASE
)
_LINK_TO = re.compile(
    r"\b([A-Za-z][\w.]*)\s+(?:ko|ke\s+paas)\b|\b(?:to|with)\s+([A-Z][\w.]*)|"
    r"\b(?:send|share|forward|whatsapp)\s+([A-Z][\w.]*)\s+(?:the|a|my)\b",
)
_LINK_HINT = re.compile(
    r"\b([A-Za-z][\w.]*)\s+(?:wali|wala|vali|vala|waali|waala)\s+(?:meeting|call|event)\b|"
    r"\b(?:meeting|call|event)\s+(?:with|about|for)\s+([A-Za-z][\w.]*)",
    re.IGNORECASE,
)
_NOT_A_CONTACT = {"usko", "unko", "mujhe", "me", "him", "her", "them", "it", "link", "meeting"}


def parse_meeting_link_request(text: str) -> MeetingLinkRequest | None:
    """\"Send the link of the meeting I just scheduled to Aadarsh on WhatsApp\" as a
    MeetingLinkRequest (contact may be empty), for when Gemini can't be asked. A request to
    schedule a new meeting is left to the meeting flow."""
    from app.services.whatsapp_commands import _MEETING_REQUEST

    if not (
        _LINK_SHARE.search(text) and _LINK_MEETING.search(text) and _LINK_SEND.search(text)
    ) or _MEETING_REQUEST.search(text):
        return None
    hint_match = _LINK_HINT.search(text)
    hint = next((g for g in hint_match.groups() if g), None) if hint_match else None
    contact = None
    for match in _LINK_TO.finditer(text):
        name = next(g for g in match.groups() if g)
        if name.lower() not in _NOT_A_CONTACT and name != hint:
            contact = name[0].upper() + name[1:]
            break
    return MeetingLinkRequest(contact or "", None, hint)


def _comm_status(intent: dict[str, Any]) -> str | None:
    kind = intent.get("type")
    if kind in ("check_email", "reply_email"):
        return CHECKING_MAIL
    if kind == "schedule_meeting":
        return CHECKING_CALENDAR
    return None


# --- Gemini's form -> the existing commands ----------------------------------------------

_EMAIL_RE = re.compile(r"^[\w.+-]+@[\w-]+(?:\.[\w-]+)+$")
_DAYS = {
    "sunday": 1,
    "monday": 2,
    "tuesday": 3,
    "wednesday": 4,
    "thursday": 5,
    "friday": 6,
    "saturday": 7,
}


def from_understanding(u: Any, user_words: list[str]) -> TurnRequest:
    """Turn Gemini's form into the command the existing code carries out."""
    from app.services.memory.commands import MemoryCommand
    from app.services.request_understanding import checked_time

    action = u.action
    # A morning or evening Gemini can't show in their words becomes a question.
    said = "\n".join(user_words[-2:])
    u = u.model_copy(
        update={
            "time": checked_time(u.time, u.time_clue, said),
            "new_time": checked_time(u.new_time, u.time_clue, said),
        }
    )
    if action in ("set_alarm", "set_timer", "show_alarms", "cancel_alarm", "stop_timer"):
        return TurnRequest("device", device_command(u))
    if action in ("check_email", "reply_email"):
        intent: dict[str, Any] = {
            "type": action,
            "sender": _clean(u.sender),
            "account_label": u.account,
            "unread_only": bool(u.unread_only),
        }
        if action == "reply_email":
            intent["query"] = _clean(u.message) or (user_words[-1] if user_words else "")
        return TurnRequest("comm", intent, CHECKING_MAIL)
    if action == "check_whatsapp":
        from app.services.whatsapp_commands import WhatsAppCommand

        return TurnRequest("whatsapp", WhatsAppCommand(kind="check", contact=_clean(u.contact)))
    if action == "send_whatsapp":
        return _whatsapp_send(u, user_words)
    if action in ("schedule_meeting", "add_calendar_event"):
        return TurnRequest("comm", meeting_intent(u), CHECKING_CALENDAR)
    if action in (
        "view_calendar",
        "reschedule_event",
        "cancel_event",
        "add_attendees",
        "remove_attendees",
    ):
        return TurnRequest("calendar", calendar_command(u), CHECKING_CALENDAR)
    if action == "call_contact":
        from app.services.phone_commands import call_command

        return TurnRequest(
            "device", call_command(_clean(u.contact), _clean(u.phone_number), u.via_whatsapp)
        )
    if action == "open_app":
        from app.services.phone_commands import open_app_command

        return TurnRequest("device", open_app_command(_clean(u.app_name)))
    if action == "unsupported":
        return TurnRequest("unsupported", _clean(u.unsupported_what) or "that")
    if action in ("remember", "forget"):
        return TurnRequest("memory", MemoryCommand(action=action, content=_clean(u.memory) or ""))
    if action in ("add_task", "complete_task", "reschedule_task", "drop_task", "view_tasks"):
        from app.services.task_commands import from_form

        # The latest message first: it may hold a time the form left out.
        said = "\n".join(reversed(user_words[-2:]))
        return TurnRequest("task", from_form(u, said))
    return TurnRequest()


def _clean(value: str | None) -> str | None:
    value = " ".join((value or "").split()).strip(" \"'“”")
    return value or None


def device_command(u: Any):
    """An alarm/timer request as the DeviceCommand the phone runs (or a question)."""
    from app.services.device_commands import (
        MAX_TIMER_SECONDS,
        DeviceCommand,
        _describe_days,
        _format_time,
        format_duration,
        parse_clock_time,
    )

    label = _clean(u.label)
    if u.action == "stop_timer":
        return DeviceCommand(kind="dismiss_timer", summary="stop the running timer")
    if u.action == "show_alarms":
        return DeviceCommand(kind="show_alarms", summary="")
    if u.action == "cancel_alarm":
        when = parse_clock_time(u.time or "") if u.time else None
        if when is None or when.ambiguous:
            return DeviceCommand(
                kind="show_alarms",
                parameters={"reason": "dismiss"},
                summary="no specific alarm named, so opening the list to choose which to turn off",
            )
        return DeviceCommand(
            kind="dismiss_alarm",
            parameters={"hour": when.hour, "minute": when.minute},
            summary=_format_time(when.hour, when.minute),
        )
    if u.action == "set_timer":
        seconds = u.timer_seconds
        if not seconds:
            return DeviceCommand(
                kind="needs_detail",
                question="The user wants a timer but did not say for how long. "
                "Ask how long the timer should be.",
            )
        if seconds < 1 or seconds > MAX_TIMER_SECONDS:
            return DeviceCommand(
                kind="needs_detail",
                question="The requested timer is longer than the 24 hours the Clock app "
                "allows. Tell the user the limit and ask for a shorter timer, or offer an "
                "alarm instead.",
            )
        params: dict[str, Any] = {"seconds": seconds}
        if label:
            params["label"] = label
        summary = format_duration(seconds) + (f" ({label})" if label else "")
        return DeviceCommand(kind="set_timer", parameters=params, summary=summary)

    # set_alarm
    if u.in_minutes:
        if u.in_minutes < 1 or u.in_minutes > 24 * 60:
            return DeviceCommand(
                kind="needs_detail",
                question="The user asked for an alarm more than a day away. Ask for the "
                "exact time instead.",
            )
        params = {"in_minutes": u.in_minutes}
        if label:
            params["label"] = label
        summary = f"in {format_duration(u.in_minutes * 60)}" + (f" ({label})" if label else "")
        return DeviceCommand(kind="set_alarm", parameters=params, summary=summary)
    when = parse_clock_time(u.time) if u.time else None
    if when is None:
        return DeviceCommand(
            kind="needs_detail",
            question="The user wants an alarm but did not say what time. Ask what time.",
        )
    if when.ambiguous:
        return DeviceCommand(
            kind="needs_detail",
            question=(
                f"The user wants an alarm at {when.raw_hour}"
                + (f":{when.minute:02d}" if when.minute else "")
                + " but did not say AM or PM. Ask which (morning or evening / subah ya shaam)."
            ),
        )
    days = sorted({_DAYS[d.lower()] for d in u.repeat_days if d.lower() in _DAYS})
    params = {"hour": when.hour, "minute": when.minute}
    if days:
        params["days"] = days
    if label:
        params["label"] = label
    summary = _format_time(when.hour, when.minute)
    if days:
        summary += f", {_describe_days(days)}"
    if label:
        summary += f" ({label})"
    return DeviceCommand(kind="set_alarm", parameters=params, summary=summary)


def meeting_intent(u: Any) -> dict[str, Any]:
    """A new meeting or calendar event in the shape the meeting flow takes."""
    from app.services.meeting_request import MAX_DURATION_MINUTES

    is_meeting = u.action == "schedule_meeting"
    emails = [e.strip() for e in [*u.emails, *u.people] if _EMAIL_RE.match(e.strip())]
    people = [p for p in (_clean(p) for p in u.people) if p and not _EMAIL_RE.match(p)]
    duration = u.duration_minutes
    if duration is not None and not 1 <= duration <= MAX_DURATION_MINUTES:
        duration = None
    title = _clean(u.title)
    if not title:
        title = (
            f"Meeting with {', '.join(people)}"
            if is_meeting and people
            else ("Meeting" if is_meeting else "Event")
        )
    return {
        "type": "schedule_meeting",
        "kind": "meeting" if is_meeting else "event",
        "title": title,
        "date": u.date,
        "time": u.time,
        "duration_minutes": duration,
        "attendees": emails if is_meeting else [],
        "people": people if is_meeting else [],
        "no_invite": bool(u.no_invite) or not is_meeting,
    }


def calendar_command(u: Any):
    """A request about existing events as the CalendarCommand the lookup takes."""
    from app.services.calendar_commands import CalendarCommand, EventTarget

    kinds = {
        "view_calendar": "view",
        "reschedule_event": "reschedule",
        "cancel_event": "cancel",
        "add_attendees": "add_attendees",
        "remove_attendees": "remove_attendees",
    }
    # Each word the user used for the event ("Rahul wali", "design review") must be in its
    # title or among its attendees: Gemini may file a name as a title word or the other
    # way round, and the event is still found.
    words = [w for w in (_clean(w) for w in [*u.event_people, *u.event_keywords]) if w]
    target = EventTarget(
        date=u.event_date,
        time=u.event_time,
        people=list(dict.fromkeys(words)),
        keywords=[],
        next_one=bool(u.event_next),
    )
    days = u.view_days if u.view_days and 1 <= u.view_days <= 31 else 1
    return CalendarCommand(
        kind=kinds[u.action],
        target=target,
        view_date=u.date,
        view_days=days,
        new_date=u.new_date,
        new_time=u.new_time,
        shift_minutes=u.shift_minutes,
        people=[p for p in (_clean(p) for p in [*u.people, *u.emails]) if p],
    )


# A word in either script: Devanagari vowel signs are not "\w", so they are listed.
_WORD = re.compile(r"[\w'\u0900-\u097f]+", re.UNICODE)
# Words a reworded message may add without them being "invented".
_FILLER = {
    "i", "i'm", "im", "am", "is", "are", "the", "a", "an", "to", "and", "of", "in", "on",
    "main", "mai", "mein", "me", "hoon", "hu", "hun", "hai", "hain", "ki", "ke", "ka", "ko",
    "se", "bhi", "toh", "ye", "yeh", "wo", "woh", "hum", "ham", "aur",
}  # fmt: skip
_GROUNDED_SHARE = 0.6


def grounded(message: str, user_words: list[str]) -> bool:
    """True when the message to send is made of what the user actually said.

    A word counts in either script: the user speaks "वह चुटिया है" and Gemini writes
    "Woh chutiya hai" — the same words, so the draft is theirs."""
    from app.services.command_text import romanize_command, sound_key

    said = {w.lower() for w in _WORD.findall(romanize_command(" ".join(user_words)))}
    said |= {w.lower() for w in _WORD.findall(" ".join(user_words))}
    said_sounds = {k for k in (sound_key(w) for w in said) if k}
    words = [
        w.lower() for w in _WORD.findall(message) if w.lower() not in _FILLER and not w.isdigit()
    ]
    if not words:
        # Only filler or numbers ("10 min"): fine if the numbers were said.
        return all(n in said for n in re.findall(r"\d+", message)) and bool(message.strip())
    roman = {w.lower() for w in _WORD.findall(romanize_command(message))}

    def was_said(word: str) -> bool:
        if word in said or word in roman & said:
            return True
        key = sound_key(word)
        return bool(key) and key in said_sounds

    hits = sum(1 for w in words if was_said(w))
    return hits / len(words) >= _GROUNDED_SHARE


def _whatsapp_send(u: Any, user_words: list[str]) -> TurnRequest:
    from app.services.whatsapp_commands import WhatsAppCommand

    contact = _clean(u.contact)
    own = _clean(u.message)
    if not contact:
        return TurnRequest(
            "whatsapp",
            WhatsAppCommand(
                kind="needs_detail",
                question="The user wants to send a WhatsApp message but did not say to whom. "
                "Ask who it should go to.",
            ),
        )
    if u.message_is_meeting_link:
        if own and not grounded(own, user_words):
            own = None
        return TurnRequest(
            "meeting_link", MeetingLinkRequest(contact, own, _clean(u.meeting_hint)), FINDING_LINK
        )
    if not own or not grounded(own, user_words):
        return TurnRequest(
            "whatsapp",
            WhatsAppCommand(
                kind="needs_detail",
                contact=contact,
                question=f"The user wants to message {contact} on WhatsApp but did not say "
                "exactly what to say. Ask what the message should say. Do not suggest or "
                "write one yourself.",
            ),
        )
    return TurnRequest("whatsapp", WhatsAppCommand(kind="send", contact=contact, message=own))


# --- doing it ----------------------------------------------------------------------------


async def carry_out(
    request: TurnRequest, message: str, user_id: str, session: AsyncSession, timezone: str
) -> TurnOutcome:
    """Do the request and gather the facts for the reply. Failures are reported to the
    reply as failures, never filled in with a guess."""
    from app.services.memory.commands import handle_memory_command

    outcome = TurnOutcome()
    memory = request.payload if request.kind == "memory" else request.memory
    if memory is not None:
        outcome.memory = await handle_memory_command(user_id, message, session, command=memory)
    if request.kind in ("none", "memory"):
        outcome.context = await _check_in(user_id, session, timezone)
        return outcome
    outcome.handled = True
    outcome.context, outcome.action = await _carry_out_command(request, user_id, session, timezone)
    return outcome


async def _check_in(user_id: str, session: AsyncSession, timezone: str) -> str | None:
    """Slipped tasks to ask about once, on a plain chat turn; never blocks the reply."""
    from app.services.task_lifecycle import follow_up_context

    try:
        return await follow_up_context(user_id, session, timezone)
    except Exception:
        logger.exception("Task check-in lookup failed")
        return None


async def _carry_out_command(
    request: TurnRequest, user_id: str, session: AsyncSession, timezone: str
) -> tuple[str | None, dict[str, Any] | None]:
    from app.services.account_status import COMMUNICATION_LOOKUP_FAILED

    if request.kind == "device":
        return request.payload.prompt_context(), request.payload.action_dict()

    if request.kind == "unsupported":
        return unsupported_context(request.payload), None

    if request.kind == "task":
        from app.services.task_commands import carry_out_task

        try:
            return await carry_out_task(request.payload, user_id, session, timezone), None
        except Exception:
            logger.exception("Task request failed")
            return TASK_FAILED, None

    if request.kind == "calendar":
        from app.services.calendar_commands import (
            CALENDAR_LOOKUP_FAILED,
            resolve_calendar_command,
        )

        try:
            return await resolve_calendar_command(request.payload, user_id, session)
        except Exception:
            logger.exception(f"Calendar lookup failed for user {user_id}")
            return CALENDAR_LOOKUP_FAILED, None

    if request.kind in ("whatsapp", "meeting_link"):
        try:
            if request.kind == "meeting_link":
                return await _share_meeting_link(request.payload, user_id, session, timezone)
            from app.services.whatsapp_commands import resolve_whatsapp_command

            return await resolve_whatsapp_command(request.payload, user_id, session)
        except Exception as e:
            logger.warning(f"WhatsApp lookup failed for user {user_id}: {e}")
            return WHATSAPP_LOOKUP_FAILED, None

    try:
        return await _carry_out_comm(request.payload, user_id, session, timezone)
    except Exception:
        logger.exception(f"Communication request failed for user {user_id}")
        return COMMUNICATION_LOOKUP_FAILED, None


def unsupported_context(what: str) -> str:
    """The reply for a request Raghvi has no way to carry out."""
    return (
        "[CAN'T DO THIS YET]\n"
        f"The user asked you to {what}. You can't do that from here yet, and nothing was "
        "done. Say so honestly and kindly, in their language, and offer what you can do "
        "instead if something fits (for example a WhatsApp message, an alarm, a meeting "
        "card). Never say it is done or that you are doing it."
    )


TASK_FAILED = (
    "[TASK: FAILED] Saving to their task list failed just now; nothing was added or "
    "changed. Say so honestly and ask them to try again in a moment."
)

WHATSAPP_LOOKUP_FAILED = (
    "[WHATSAPP: LOOKUP FAILED] Tell the user you couldn't check WhatsApp "
    "messages right now. Do not guess or claim anything was sent."
)


async def _carry_out_comm(
    intent: dict[str, Any], user_id: str, session: AsyncSession, timezone: str
) -> tuple[str | None, dict[str, Any] | None]:
    from app.services.account_status import EMAIL_NOT_CONNECTED, has_email_account
    from app.services.communication_service import CommunicationService

    kind = intent.get("type")
    if kind in ("check_email", "reply_email") and not await has_email_account(user_id, session):
        # Without a connected account, "no emails" would be a guess, not a fact.
        return EMAIL_NOT_CONNECTED, None
    if kind == "check_email":
        from app.services.email_lookup import check_email_context

        return await check_email_context(intent, user_id, session, timezone), None
    if kind == "reply_email":
        return await _reply_email(intent, user_id, session)
    if kind == "schedule_meeting":
        return await CommunicationService.propose_meeting(intent, user_id, session, timezone)
    return None, None


async def _reply_email(
    intent: dict[str, Any], user_id: str, session: AsyncSession
) -> tuple[str, dict[str, Any] | None]:
    from app.services.communication_service import CommunicationService

    emails = await CommunicationService.get_emails(
        user_id=user_id,
        sender_query=intent.get("sender"),
        account_label_query=intent.get("account_label"),
        limit=1,
        session=session,
    )
    if not emails:
        return "[COMMUNICATION STATUS: No email found to reply to]", None
    target = emails[0]
    thread = await CommunicationService.get_email_thread(
        user_id=user_id, email_id=target.id, session=session
    )
    draft = CommunicationService.draft_human_email_reply(
        target_email=target, thread=thread, user_instructions=intent.get("query")
    )
    context = (
        "[COMMUNICATION STATUS: EMAIL REPLY DRAFTED]\n"
        f"Account: {target.account_label or 'Default'} ({target.recipient})\n"
        f"Email from: {target.sender_name} <{target.sender}>\n"
        f"Subject: {target.subject}\n"
        f"Original content: {target.body}\n"
        f"Prepared completely human reply:\n{draft}\n"
        "Action: Tell user what was asked and what you are replying."
    )
    action = {
        "action_type": "draft_email",
        "parameters": {
            "recipient": target.sender,
            "subject": f"Re: {target.subject}",
            "body": draft,
        },
        "description": f"Reply to {target.sender_name}",
    }
    return context, action


async def _share_meeting_link(
    request: MeetingLinkRequest, user_id: str, session: AsyncSession, timezone: str
) -> tuple[str, dict[str, Any] | None]:
    """A WhatsApp draft carrying the real link of the meeting the user means."""
    from app.services.whatsapp_commands import WhatsAppCommand, resolve_whatsapp_command

    meeting = await find_meeting_link(request.hint, user_id, session, timezone)
    if meeting is None:
        return (
            "[WHATSAPP: NO MEETING LINK FOUND]\n"
            f"The user wants to send a meeting link to {request.contact}, but no meeting "
            "with a video link matches (none created through Raghvi recently, and none in "
            "their Google Calendar soon). Nothing was drafted. Tell them you couldn't find "
            "that meeting's link and ask which meeting they mean, or offer to set one up. "
            "Never make up a link.",
            None,
        )
    if isinstance(meeting, list):
        listed = "\n".join(f"- {m['label']}" for m in meeting)
        return (
            "[WHATSAPP: WHICH MEETING?]\n"
            f"Several meetings could be the one to share with {request.contact}:\n{listed}\n"
            "Nothing was drafted. Ask which one they mean.",
            None,
        )
    text = (
        f"{request.own_words}\n{meeting['link']}"
        if request.own_words
        else (f"{meeting['title']}: {meeting['link']}")
    )
    context, action = await resolve_whatsapp_command(
        WhatsAppCommand(kind="send", contact=request.contact, message=text), user_id, session
    )
    note = f"\nThe link is for: {meeting['label']} (taken from the real event)."
    return context + note, action


async def find_meeting_link(
    hint: str | None, user_id: str, session: AsyncSession, timezone: str
) -> dict[str, Any] | list[dict[str, Any]] | None:
    """The meeting the hint points at, with its real link: one dict, several to choose
    from, or None. Meetings Raghvi created come first, then upcoming Google Calendar
    events that have a Meet link."""
    candidates = await recent_meetings(user_id, session, timezone)
    try:
        candidates += await _upcoming_calendar_meetings(user_id, session, timezone)
    except Exception as e:
        logger.warning(f"Couldn't read upcoming events for a meeting link: {e}")
    seen: set[str] = set()
    unique = []
    for c in candidates:
        if c["link"] not in seen:
            seen.add(c["link"])
            unique.append(c)
    if not unique:
        return None
    words = [
        w
        for w in _WORD.findall((hint or "").lower())
        if w not in {"latest", "last", "recent", "the", "meeting", "abhi", "wali", "wala"}
    ]
    if not words:
        return unique[0]  # "the meeting I just made": the newest one Raghvi created
    matches = [c for c in unique if all(w in c["label"].lower() for w in words)]
    if not matches:
        matches = [c for c in unique if any(w in c["label"].lower() for w in words)]
    if len(matches) == 1:
        return matches[0]
    if not matches:
        return None
    return matches[:5]


async def _upcoming_calendar_meetings(
    user_id: str, session: AsyncSession, timezone: str
) -> list[dict[str, Any]]:
    from app.services import calendar_service as cal
    from app.services.meeting_time import format_meeting_start

    _, token = await cal.google_access(user_id, session)
    if not token:
        return []
    now = datetime.now(UTC)
    events = await cal.list_upcoming(token, now - timedelta(hours=2), now + timedelta(days=14))
    tz = _zone(timezone)
    found = []
    for e in events:
        if not e.meet_link:
            continue
        people = ", ".join(e.attendees)
        when = format_meeting_start(e.start.astimezone(tz))
        label = " · ".join(x for x in (e.title, when, people) if x)
        found.append({"label": label, "link": e.meet_link, "title": e.title})
    return found
