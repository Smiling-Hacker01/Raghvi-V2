"""Understand what the user wants done, in their own words, with Gemini.

Every chat turn, Gemini reads the latest message with the last few turns and fills in a
fixed form: which action (or none) and its details, exactly as the user gave them. No
phrase lists: "koi nayi mail hai kya", "inbox mein kuch aaya?" and "any mail from HR?"
are all understood the same way, and so is an answer to Raghvi's own question ("kal 4
baje") or a reference to something earlier ("abhi wali meeting ka link Rahul ko bhej do").

Gemini only *reads* the request. It never acts: the form is checked and carried out by
the same code as before (confirm cards, account checks, "connect in Settings"), and dates,
times and links are resolved from real data, never taken on Gemini's word.

When Gemini is switched off, has no key, fails or is slow, ``understand_request`` returns
None and the caller falls back to the built-in pattern parsers.
"""

import asyncio
import json
import logging
import re
from datetime import datetime, timedelta
from typing import Literal

from pydantic import BaseModel, Field, ValidationError

logger = logging.getLogger(__name__)

Action = Literal[
    "none",
    "set_alarm",
    "set_timer",
    "show_alarms",
    "cancel_alarm",
    "stop_timer",
    "check_email",
    "reply_email",
    "check_whatsapp",
    "send_whatsapp",
    "schedule_meeting",
    "add_calendar_event",
    "view_calendar",
    "reschedule_event",
    "cancel_event",
    "add_attendees",
    "remove_attendees",
    "remember",
    "forget",
    "add_task",
    "complete_task",
    "reschedule_task",
    "drop_task",
    "view_tasks",
    "call_contact",
    "open_app",
    "unsupported",
]

ACTIONS: tuple[str, ...] = Action.__args__  # type: ignore[attr-defined]


class UnderstoodRequest(BaseModel):
    """What the user wants done. Every detail is what they said, or empty."""

    action: Action = "none"
    # When: a calendar date and a clock time as the user meant them.
    date: str | None = None
    time: str | None = None
    in_minutes: int | None = None
    timer_seconds: int | None = None
    repeat_days: list[str] = Field(default_factory=list)
    label: str | None = None
    # New meetings and events.
    title: str | None = None
    duration_minutes: int | None = None
    people: list[str] = Field(default_factory=list)
    emails: list[str] = Field(default_factory=list)
    no_invite: bool = False
    # WhatsApp.
    contact: str | None = None
    message: str | None = None
    message_is_meeting_link: bool = False
    meeting_hint: str | None = None
    # Email.
    sender: str | None = None
    account: Literal["work", "personal", "college"] | None = None
    unread_only: bool = False
    # Which existing calendar event, and what changes.
    event_date: str | None = None
    event_time: str | None = None
    event_people: list[str] = Field(default_factory=list)
    event_keywords: list[str] = Field(default_factory=list)
    event_next: bool = False
    new_date: str | None = None
    new_time: str | None = None
    shift_minutes: int | None = None
    view_days: int | None = None
    # Remember / forget.
    memory: str | None = None
    # Tasks: what to do (add) or which one (complete), and how important.
    task: str | None = None
    priority: Literal["low", "medium", "high", "urgent"] | None = None
    task_kind: Literal["task", "habit", "goal"] | None = None
    # Calls and apps: the phone finds the contact or the app.
    phone_number: str | None = None
    via_whatsapp: bool = False
    app_name: str | None = None
    # Something Raghvi can't do (yet): a few words saying what it was.
    unsupported_what: str | None = None
    # The user's own words that show a time is morning or evening ("tadke", "pm").
    time_clue: str | None = None


# How many open task titles the model sees, to read "gym gaya tha" as ticking one off.
OPEN_TASKS_SHOWN = 25

_INSTRUCTIONS = """\
You read one chat message sent to Raghvi, a personal assistant app, and fill in a form
saying what the user wants Raghvi to DO right now. You never reply to the user.

Today is {today} ({weekday}) in the user's timezone {timezone}; the time is {clock}.
Dates for the next two weeks:
{calendar}

ACTIONS (pick exactly one):
- set_alarm: an alarm on the phone. time, or in_minutes ("in 20 minutes"); repeat_days
  (english weekday names, all seven for daily); label.
- set_timer: a countdown. timer_seconds; label.
- show_alarms: see/list/edit alarms. cancel_alarm: turn off an alarm (time if said).
- stop_timer: stop the running timer.
- check_email: anything about reading/checking their mail or inbox. sender if they name
  who it is from; account work/personal/college if they say; unread_only only if they
  say unread.
- reply_email: reply to an email. message = what to say, if they said it.
- check_whatsapp: read WhatsApp messages. contact if they name someone. (Just opening the
  WhatsApp app is open_app.)
- send_whatsapp: send a WhatsApp message. contact = the person exactly as named.
  message = the words to send, taken from what the user said, in the same script they
  used (you may turn "bol do ki main late hoon" into "Main late hoon", or "बोल दो कि मैं
  लेट हूँ" into "मैं लेट हूँ"), never invented, translated or expanded. If they want to send the link of
  a meeting, set message_is_meeting_link=true, meeting_hint = words identifying which
  meeting ("latest" if they mean the one just made), and message = any words of their own.
- schedule_meeting: a NEW meeting with people (gets a video link). title, date, time,
  duration_minutes, people (names), emails (addresses given), no_invite if they say
  not to invite anyone.
- add_calendar_event: put a NEW plain event/block on their calendar (no meeting, no
  invites). title, date, time, duration_minutes.
- view_calendar: what is on their calendar/schedule. date; view_days (7 for a week).
- reschedule_event / cancel_event / add_attendees / remove_attendees: change an EXISTING
  event. Describe which one with event_date, event_time, event_people (people in it:
  "Rahul wali meeting" -> ["Rahul"]), event_keywords (words of its title), event_next
  (the next one). For reschedule: new_date and/or new_time, or
  shift_minutes (negative for earlier). For attendees: people and/or emails.
- add_task: they want something on their to-do list, or to be reminded to do something
  later ("remind me to pay rent on Friday", "kal 5 baje Sahil ko call karna yaad dila
  dena", "task add karo report bhejna", "doodh lana list mein daal do", "mujhe parso
  tak assignment submit karna hai, yaad dilana", "roz subah 6 baje gym jaana hai, track
  karna", "is mahine ke end tak Python seekhna hai"). task = the thing to do, short, in
  their words and script, without the day/time words ("Sahil ko call karna", "Pay rent").
  task_kind:
    task  = a one-off thing done in one go on one day (bill, call, buy milk, submit).
    habit = something to do every day (roz, daily, har din, every morning). No date.
    goal  = bigger work over days or weeks with a deadline (learn, finish a project,
            prepare for an exam, lose weight).
  date and time if they said them (for a habit, time = its daily time). priority
  high/urgent only if they say it is important/urgent/zaroori. An alarm is only when they
  say alarm or waking up.
- complete_task: they say a task on their list is done, or ask to tick/mark it ("rent
  wala task ho gaya", "mark gym as done", "aaj ka gym ho gaya"). This includes telling
  Raghvi they did one of the OPEN TASKS AND HABITS below ("aaj gym gaya tha", "padh
  liya", "5 baje nahi uth paya par gym gaya" -> the gym one). task = the words
  identifying it. Something they did that is not on that list is none.
- reschedule_task: move a task to another day or give a goal more time ("rent wala kal
  pe shift kar do", "haan kal subah rakh do" after Raghvi asked about a task, "Python ki
  deadline 15 Jan kar do"), or set a daily habit's reminder time ("gym ka time 7 baje kar
  do", or a time given when Raghvi asked when to remind them). task = which one (from the
  conversation if they say "woh" / "it" or answer Raghvi's question); date and/or time =
  the new one.
- drop_task: they no longer want a task or habit ("gym wala chhod do", "rent task hata
  do", "stop tracking padhai"). task = which one.
- view_tasks: they ask what is on their task/to-do list or what they have to do
  ("mere tasks batao", "aaj kya kya karna hai", "what's pending"). date if they name a day.
- call_contact: phone someone NOW ("Adarsh ko call karo", "call mom", "mummy ko phone
  lagao", "9876543210 pe call karo"). contact = the person exactly as named; phone_number
  if they gave digits; via_whatsapp if they say a WhatsApp call. A call to make later or a
  reminder to call is add_task; talking about a call that happened is none.
- open_app: open an app on their phone ("YouTube kholo", "open Instagram", "whatsapp open
  karna jara"). app_name = the app as named, in English letters ("YouTube").
- remember: they ask Raghvi to remember something. memory = what, in their words.
- forget: they ask Raghvi to forget something. memory = what.
- unsupported: they clearly want Raghvi to DO something on their phone or accounts that
  is not in this list (send a new email, book a cab, play a song, pay someone).
  unsupported_what = a few words saying what. If it IS one of the actions
  above but details are missing ("Rahul ko whatsapp karo"), use that action with the
  missing details empty, never unsupported.
- none: anything else — chatting, questions about how things work, opinions, asking
  whether something exists, and telling Raghvi about something that already happened
  ("maine kal Rahul ko mail kiya tha", "my alarm didn't ring", "meeting achhi rahi"):
  a request is something they want done now. ("yaad rakhna" is remember; "yaad dila
  dena" is add_task.)

RULES:
- Use the conversation: if the latest message answers Raghvi's question about an
  unfinished request ("kal 4 baje", "subah", "rahul@x.com", "sirf mere liye"), fill the
  form for that whole request with everything said so far. If the latest message is
  about something else, ignore the old request.
- If they ask for two things, fill in the first one only.
- date: YYYY-MM-DD, only if they said a day: from the table above for the next two weeks;
  for a later day they name ("15 January", "end of the month") work out the exact date.
  "kal subah", "kal shaam" have the day kal (tomorrow). Never guess a day.
- time: a clock time they said, as 24-hour HH:MM ("05:00", "18:30") when morning or
  evening is clear from what they MEAN: any word for morning, afternoon, evening or
  night in any language or spelling, am/pm, a 24-hour time, or what they will be doing
  (waking up is morning, dinner is evening, going to sleep is night). If the hour is
  said but nothing in the message tells morning from evening, write "H baje" ("6 baje",
  "6:30 baje"): Raghvi will ask. Never guess, and never assume the hour is the morning
  or evening one because it is more common. "roz tadke 5 baje uthna" -> "05:00";
  "dinner ke baad 9 baje walk" -> "21:00"; "kal 8 baje bill bharna" -> "8 baje".
  Empty if no time was said. The same goes for new_time.
- time_clue: with a time (or new_time) in HH:MM, the word(s) in the user's messages that
  show morning or evening, copied exactly as they wrote them ("tadke", "dinner ke baad",
  "pm", "সকালে", "17:00"). Something that can happen at either time (gym, a call, a bill,
  a meeting, a doctor) is no clue. If there is no clue, time_clue is empty and the time
  is written "H baje".
- Never invent names, addresses, message words, titles or times. Leave unknown details
  empty: Raghvi will ask for them.
- Words may be in Hindi (Devanagari), Hinglish or English. Write people's names in
  English letters, as a phone would save them (राहुल -> Rahul).

{recent}{tasks}
CONVERSATION (oldest first; the last line is the message to read):
{conversation}
"""


_TWENTY_FOUR_HOUR = re.compile(r"([01]\d|2[0-3]):([0-5]\d)")
_LETTER = re.compile(r"[^\W\d_]")


def _plain(text: str) -> str:
    return " ".join(text.casefold().split())


def checked_time(value: str | None, clue: str | None, said: str) -> str | None:
    """Gemini's 24-hour time, kept only when it is backed by what the user said: the words
    it gives as the clue for morning or evening are really in their message, or they
    typed that 24-hour time themselves. Otherwise the bare hour ("8 baje"), so Raghvi asks
    instead of setting something 12 hours off. Other forms pass through unchanged."""
    if not value:
        return value
    exact = _TWENTY_FOUR_HOUR.fullmatch(value.strip())
    if not exact:
        return value
    hour, minute = int(exact.group(1)), int(exact.group(2))
    if clue and _LETTER.search(clue) and _plain(clue) in _plain(said):
        return value
    if (hour >= 13 or hour == 0) and re.search(rf"(?<!\d){hour}[:.]{minute:02d}(?!\d)", said):
        return value
    shown = hour % 12 or 12
    return f"{shown}:{minute:02d} baje" if minute else f"{shown} baje"


def _calendar_table(now: datetime) -> str:
    rows = []
    for offset in range(15):
        day = now.date() + timedelta(days=offset)
        tag = " (today)" if offset == 0 else " (tomorrow, kal)" if offset == 1 else ""
        rows.append(f"  {day.isoformat()} {day.strftime('%A')}{tag}")
    return "\n".join(rows)


def build_prompt(
    conversation: list[dict[str, str]],
    now: datetime,
    timezone: str,
    recent_meetings: list[str] | None = None,
    open_tasks: list[str] | None = None,
) -> str:
    """The instructions plus the conversation, for one understanding call."""
    lines = []
    for turn in conversation:
        who = "User" if turn.get("role") == "user" else "Raghvi"
        text = " ".join((turn.get("content") or "").split())
        lines.append(f"{who}: {text[:600]}")
    recent = ""
    if recent_meetings:
        recent = "MEETINGS RAGHVI SET UP RECENTLY (newest first):\n" + "\n".join(
            f"  - {m}" for m in recent_meetings
        )
        recent += "\n"
    tasks = ""
    if open_tasks:
        tasks = (
            "OPEN TASKS AND HABITS (not done yet today):\n"
            + "\n".join(f"  - {t}" for t in open_tasks[:OPEN_TASKS_SHOWN])
            + "\n"
        )
    return _INSTRUCTIONS.format(
        today=now.date().isoformat(),
        weekday=now.strftime("%A"),
        timezone=timezone,
        clock=now.strftime("%I:%M %p").lstrip("0"),
        calendar=_calendar_table(now),
        recent=recent,
        tasks=tasks,
        conversation="\n".join(lines),
    )


def parse_reply(text: str) -> UnderstoodRequest | None:
    """The form from Gemini's JSON reply, or None if it isn't a valid form."""
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        logger.warning("Request understanding returned non-JSON")
        return None
    if not isinstance(data, dict):
        return None
    if data.get("action") not in ACTIONS:
        data["action"] = "none"
    try:
        return UnderstoodRequest.model_validate(data)
    except ValidationError as e:
        logger.warning(f"Request understanding returned an invalid form: {e.error_count()} errors")
        return None


async def understand_request(
    conversation: list[dict[str, str]],
    now: datetime,
    timezone: str,
    recent_meetings: list[str] | None = None,
    open_tasks: list[str] | None = None,
) -> UnderstoodRequest | None:
    """What the last message in ``conversation`` asks Raghvi to do.

    None when understanding is unavailable (off, no key, error, timeout): the caller then
    uses the pattern parsers. A form with action "none" means: nothing to do, just talk.
    """
    from app.core.config import get_settings

    settings = get_settings()
    if not settings.request_understanding_enabled or not settings.gemini_api_key:
        return None
    if not conversation:
        return None
    prompt = build_prompt(conversation, now, timezone, recent_meetings, open_tasks)
    try:
        text = await asyncio.wait_for(
            _ask_with_retry(prompt, settings.request_understanding_model or settings.gemini_model),
            timeout=settings.request_understanding_timeout_seconds,
        )
    except TimeoutError:
        logger.warning("Request understanding timed out; using the pattern parsers")
        return None
    except Exception as e:
        code = getattr(e, "code", None) or getattr(e, "status_code", None) or "?"
        logger.warning(
            f"Request understanding failed ({type(e).__name__} {code}); using the parsers"
        )
        return None
    return parse_reply(text)


_client = None
_RETRY_DELAY_SECONDS = 0.4


async def _ask_with_retry(prompt: str, model: str) -> str:
    """Gemini is often briefly overloaded (503): one quick retry, within the timeout."""
    try:
        return await _ask_gemini(prompt, model)
    except Exception as e:
        if not _is_overloaded(e):
            raise
        logger.info("Gemini busy while understanding a request; retrying once")
        await asyncio.sleep(_RETRY_DELAY_SECONDS)
        return await _ask_gemini(prompt, model)


def _is_overloaded(error: Exception) -> bool:
    code = getattr(error, "code", None) or getattr(error, "status_code", None)
    # Not 429: over quota, a retry only uses up more of it.
    return code in (500, 503) or "503" in str(error)[:40] or "UNAVAILABLE" in str(error)


async def _ask_gemini(prompt: str, model: str) -> str:
    """One JSON-only Gemini call shaped by the form's schema."""
    global _client
    from google.genai import Client
    from google.genai.types import GenerateContentConfig

    from app.core.config import get_settings

    if _client is None:
        _client = Client(api_key=get_settings().gemini_api_key)
    response = await _client.aio.models.generate_content(
        model=model,
        contents=prompt,
        config=GenerateContentConfig(
            temperature=0.0,
            max_output_tokens=600,
            response_mime_type="application/json",
            response_schema=UnderstoodRequest,
        ),
    )
    return response.text or ""
