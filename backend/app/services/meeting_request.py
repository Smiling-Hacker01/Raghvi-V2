"""Recognise a request to put something new on the user's calendar.

Two kinds of request become the same confirm-first proposal:

- a meeting ("schedule a meeting with Rahul tomorrow at 4 pm", "kal 4 baje meeting rakh do"),
  which gets a Google Meet link and invites the people named;
- a plain calendar event ("add study to my calendar at 5 pm for 3 hours",
  "calendar mein add kar do kal shaam 5 baje padhai"), which gets no Meet link.

Only what the user said is extracted. A missing date or time stays None so the caller
asks instead of guessing; people named without an email address are returned by name,
to be matched to an address the user has really used, or asked for.
"""

import re
from typing import Any

from app.services.meeting_time import find_date_phrase, find_time_phrase

DEFAULT_DURATION_MINUTES = 60
MAX_DURATION_MINUTES = 12 * 60

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")

_MEETING_PHRASES = (
    "schedule meeting",
    "schedule the meeting",
    "meeting schedule",
    "google meet",
    "calendar invite",
    "schedule a call",
    "schedule call",
    "set up a meeting",
    "setup meeting",
    "set up a call",
    "book a call",
)
_MEETING_NOUN = re.compile(r"\b(?:meeting|meet)\b", re.IGNORECASE)
_MEETING_VERB = re.compile(
    r"\b(?:schedule|book|set\s*up|setup|set|fix|arrange|organi[sz]e|create|plan|"
    r"rakh|rakho|rakhna|rakh\s*do|karo|kardo|kar\s*do|kar\s*dena|kar\s*dijiye|krdo|"
    r"invite|bhej|bhejo|add)\b",
    re.IGNORECASE,
)
# Talking about a meeting rather than asking for one.
_NOT_A_REQUEST = re.compile(
    r"\b(?:i\s+(?:had|have\s+had|attended|scheduled)|was\s+scheduled|went|yesterday|"
    r"cancel\w*|re-?schedule\w*|postpone\w*|prepone\w*|kaisi\s+rahi|how\s+was)\b",
    re.IGNORECASE,
)

_CALENDAR = re.compile(r"\bcalend[ae]r\b", re.IGNORECASE)
_CALENDAR_ADD = re.compile(
    r"\b(?:add|put|daal|daalo|dal|likh|likho|save|block|mark|create|schedule|set|note|"
    r"enter|kar\s*do|kardo|krdo|karo)\b",
    re.IGNORECASE,
)
_CALENDAR_QUESTION = re.compile(
    r"\b(?:what'?s|what\s+is|show|check|see|any|do\s+i\s+have|kya\s+hai|batao|dikhao)\b",
    re.IGNORECASE,
)

# The thing being added: "add <X> to my calendar", "calendar mein <X> add kar do",
# "calendar mein add kar do ki <X>".
_ADD_TO_CALENDAR = re.compile(
    r"\b(?:add|put|save|block|note|enter)\s+(?P<what>.+?)\s+(?:to|in|into|on)\s+"
    r"(?:my\s+|the\s+)?calend[ae]r\b",
    re.IGNORECASE,
)
_CALENDAR_THEN_WHAT = re.compile(
    r"\bcalend[ae]r\s+(?:mein|me|main|mai|par|pe|pr)\s+(?P<what>.+?)\s+"
    r"(?:add|daal|daalo|dal|likh|likho|save|note|block|kar\s*do|kardo|krdo|karo)\b",
    re.IGNORECASE,
)
_CALENDAR_ADD_THEN_WHAT = re.compile(
    r"\bcalend[ae]r\s+(?:mein|me|main|mai|par|pe|pr)\s+(?:add|daal|daalo|dal|likh|likho|save|"
    r"note)\s+(?:kar\s*do|kardo|krdo|karo|do|dena|kar\s*dena)?\s*(?P<what>.+)$",
    re.IGNORECASE,
)
_CLAUSE_AFTER = re.compile(r"\b(?:ki|that|ke\s+liye\s+ki)\s+(?P<what>.+)$", re.IGNORECASE)
_TOPIC = re.compile(
    r"\b(?:regarding|about|for|on\s+the\s+topic\s+of)\s+(?P<what>.+?)"
    r"(?=\s+(?:and\s+(?:send|invite)|with|at|on|tomorrow|today|kal|aaj)\b|[.,!?]|$)",
    re.IGNORECASE,
)

_PEOPLE_WITH = re.compile(
    r"\bwith\s+(?P<who>.+?)(?=\s+(?:on|at|about|regarding|tomorrow|today|kal|aaj|parso|for|"
    r"to|from|and\s+(?:send|invite)|ke\s+liye)\b|[.,!?]|$)",
    re.IGNORECASE,
)
_PEOPLE_HINDI = re.compile(
    r"(?<![\w@.])(?P<who>[A-Za-z\u0900-\u097f][\w\u0900-\u097f]*)\s+(?:ke\s+saath|ke\s+sath|ke\s+sat|ko\s+(?:bhi\s+)?"
    r"(?:invite|invitation))\b",
    re.IGNORECASE,
)
_SPLIT_PEOPLE = re.compile(r"\s*(?:,|&|\band\b|\baur\b)\s*", re.IGNORECASE)
_SELF = {"me", "myself", "mujhe", "khud", "mere", "mera", "meri", "i", "us", "hum", "self"}
_NAME_STOP = {
    "the", "a", "an", "my", "our", "team", "everyone", "them", "him", "her", "someone",
    "please", "pm", "am", "baje", "kal", "aaj", "parso", "today", "tomorrow", "meeting",
    "call", "kar", "do", "ko", "ke", "ki", "ka", "hai", "is", "it", "this", "that",
}  # fmt: skip

# Words removed from an event title: dates, times, filler and the command itself.
_TITLE_NOISE = re.compile(
    r"\b(?:today|tomorrow|tonight|aaj|kal|parso|day\s+after\s+tomorrow|subah|shaam|sham|"
    r"raat|dopahar|morning|evening|afternoon|night|at|on|for|from|to|in|ke|ka|ki|liye|"
    r"hai|hain|karna|karni|krna|kar|karo|kardo|krdo|do|dena|please|plz|my|the|a|an|"
    r"mujhe|mera|meri|mere|add|calend[ae]r|mein|me|main|mai|daal|daalo|dal|likh|likho|"
    r"save|put|schedule|set|event|hours?|hrs?|minutes?|mins?|ghante|ghanta|ghanton|"
    r"minat|baje|am|pm|o'?clock)\b",
    re.IGNORECASE,
)


def _duration_minutes(text: str) -> int | None:
    """The length the user gave ("for 3 hours", "3 ghante", "aadha ghanta"), or None."""
    from app.services.device_commands import parse_duration_seconds

    # Clock times are not durations ("4:30 pm", "5 baje").
    cleaned = re.sub(r"\d{1,2}[:.]\d{2}", " ", text)
    cleaned = re.sub(r"\d{1,2}\s*(?:am|pm|a\.m\.|p\.m\.|baje)\b", " ", cleaned, flags=re.I)
    seconds = parse_duration_seconds(cleaned)
    if not seconds:
        return None
    return max(5, round(seconds / 60))


def _people(text: str) -> list[str]:
    """People named without an email address, as written ("Rahul", "Priya Sharma")."""
    found: list[str] = []
    candidates: list[str] = []
    for m in _PEOPLE_WITH.finditer(text):
        candidates.extend(_SPLIT_PEOPLE.split(m.group("who")))
    candidates.extend(m.group("who") for m in _PEOPLE_HINDI.finditer(text))
    for raw in candidates:
        name = re.sub(r"^(?:mr|ms|mrs|dr)\.?\s+", "", raw.strip(" .,!?"), flags=re.I)
        if not name or "@" in name or _EMAIL.search(name):
            continue
        words = name.split()
        if len(words) > 3 or any(w.lower() in _SELF for w in words):
            continue
        if all(w.lower() in _NAME_STOP for w in words) or any(c.isdigit() for c in name):
            continue
        pretty = " ".join(w[:1].upper() + w[1:] for w in words)
        if pretty.lower() not in (f.lower() for f in found):
            found.append(pretty)
    return found


def _start_time(text: str) -> str | None:
    """The start time, with AM/PM taken from words like "shaam" or "raat" when given
    ("raat 9 baje" is 9 PM, not the 9 AM a bare "9 baje" would read as)."""
    from app.services.device_commands import parse_clock_time

    phrase = find_time_phrase(text)
    clock = parse_clock_time(text)
    if clock is None or clock.ambiguous or clock.hour is None:
        return phrase
    if phrase and re.search(r"\b(?:am|pm|a\.m\.|p\.m\.)\b|^\d{1,2}:\d{2}$", phrase, re.I):
        return phrase  # already exact
    hour12 = clock.hour % 12 or 12
    return f"{hour12}:{clock.minute:02d} {'am' if clock.hour < 12 else 'pm'}"


def _clean_title(text: str) -> str:
    text = _EMAIL.sub(" ", text)
    text = re.sub(r"\d{1,2}(?:[:.]\d{2})?", " ", text)
    text = _TITLE_NOISE.sub(" ", text)
    text = re.sub(r"[^\w\s'&\u0900-\u097f-]", " ", text)
    return re.sub(r"\s+", " ", text).strip()[:100]


def _event_title(text: str) -> str:
    for pattern in (_ADD_TO_CALENDAR, _CALENDAR_THEN_WHAT, _CLAUSE_AFTER, _CALENDAR_ADD_THEN_WHAT):
        m = pattern.search(text)
        if m:
            title = _clean_title(m.group("what"))
            if title:
                return title[:1].upper() + title[1:]
    return "Event"


def _meeting_title(text: str, people: list[str]) -> str:
    topic = _TOPIC.search(text)
    if topic:
        title = topic.group("what").strip(" .,!?")
        # "for 30 minutes" / "for tomorrow" is not a topic.
        if title and _clean_title(title) and not re.match(r"\d", title):
            return title[:100]
    if people:
        return f"Meeting with {', '.join(people)}"[:100]
    return "Meeting"


def is_meeting_request(text: str) -> bool:
    lower = text.lower()
    if _NOT_A_REQUEST.search(lower):
        return False
    if any(p in lower for p in _MEETING_PHRASES):
        return True
    return bool(_MEETING_NOUN.search(lower) and _MEETING_VERB.search(lower))


def is_calendar_add_request(text: str) -> bool:
    lower = text.lower()
    if not _CALENDAR.search(lower) or _NOT_A_REQUEST.search(lower):
        return False
    if _CALENDAR_QUESTION.search(lower) and not _ADD_TO_CALENDAR.search(lower):
        return False
    return bool(_CALENDAR_ADD.search(lower))


def parse_meeting_request(text: str) -> dict[str, Any] | None:
    """The new meeting or calendar event the user asked for, or None.

    Keys: type ("schedule_meeting"), kind ("meeting" | "event"), title, date, time,
    duration_minutes (None when not said), attendees (email addresses), people (names
    without an address), no_invite (the user said to invite nobody).
    """
    from app.services.command_text import NO_INVITE, romanize_command

    text = " ".join(romanize_command(text or "").split())
    if not text:
        return None
    meeting = is_meeting_request(text)
    if not meeting and not is_calendar_add_request(text):
        return None

    people = _people(text)
    return {
        "type": "schedule_meeting",
        "kind": "meeting" if meeting else "event",
        "title": _meeting_title(text, people) if meeting else _event_title(text),
        "date": find_date_phrase(text),
        "time": _start_time(text),
        "duration_minutes": _duration_minutes(text),
        "attendees": _EMAIL.findall(text),
        "people": people,
        "no_invite": bool(NO_INVITE.search(text)),
    }
