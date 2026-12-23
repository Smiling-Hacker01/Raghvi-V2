"""Resolve a spoken meeting date and time into an exact, timezone-aware datetime.

Raghvi must never guess a meeting time. Anything that cannot be resolved to one
unambiguous future moment raises MeetingTimeError, so the caller can ask the user
instead of booking the wrong slot.
"""

import re
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DEFAULT_MEETING_TIMEZONE = "Asia/Kolkata"

_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")

# "4 pm", "4:30pm", "4.30 p.m.", "16:00", "4 baje"
_TIME_RE = re.compile(
    r"^(?P<hour>\d{1,2})(?:[:.](?P<minute>\d{2}))?\s*(?P<suffix>am|pm|a\.m\.|p\.m\.|baje)?$"
)


class MeetingTimeError(ValueError):
    """The meeting date or time is missing, ambiguous, invalid, or in the past."""


def get_timezone(tz_name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(tz_name or DEFAULT_MEETING_TIMEZONE)
    except (ZoneInfoNotFoundError, ValueError) as e:
        raise MeetingTimeError(f"Unknown timezone '{tz_name}'") from e


_DATE_PHRASES = (
    # Longest phrases first, so "day after tomorrow" isn't read as "tomorrow".
    "day after tomorrow",
    "parso",
    "tomorrow",
    "kal",
    "today",
    "aaj",
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
)


def find_date_phrase(text: str) -> str | None:
    """The first date the text mentions ("2026-12-20", "tomorrow", "friday"), or None."""
    lower = text.lower()
    iso = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", lower)
    if iso:
        return iso.group(1)
    for phrase in _DATE_PHRASES:
        if re.search(rf"\b{phrase}\b", lower):
            return phrase
    return None


def find_time_phrase(text: str) -> str | None:
    """The first clock time the text mentions ("4 pm", "4:30pm", "5 baje", "16:00")."""
    lower = text.lower()
    match = re.search(
        r"\b(\d{1,2}(?:[:.]\d{2})?\s*(?:am|pm|a\.m\.|p\.m\.|baje))(?!\w)", lower
    ) or re.search(r"\b((?:[01]?\d|2[0-3]):[0-5]\d)\b", lower)
    return match.group(1) if match else None


def resolve_meeting_date(date_text: str | None, today: date) -> date:
    text = (date_text or "").strip().lower()
    if not text:
        raise MeetingTimeError("The meeting date is missing")

    try:
        return date.fromisoformat(text)
    except ValueError:
        pass

    if text in ("today", "aaj"):
        return today
    if text in ("day after tomorrow", "parso", "parson"):
        return today + timedelta(days=2)
    # "kal" means both yesterday and tomorrow; for a meeting it can only be tomorrow.
    if text in ("tomorrow", "kal"):
        return today + timedelta(days=1)
    if text in _WEEKDAYS:
        # "On Friday" said on a Friday means next week's Friday.
        days_ahead = (_WEEKDAYS.index(text) - today.weekday()) % 7 or 7
        return today + timedelta(days=days_ahead)

    raise MeetingTimeError(f"Couldn't understand the meeting date '{date_text}'")


def resolve_meeting_time(time_text: str | None) -> time:
    text = (time_text or "").strip().lower()
    if not text:
        raise MeetingTimeError("The meeting time is missing")

    match = _TIME_RE.match(text)
    if not match:
        raise MeetingTimeError(f"Couldn't understand the meeting time '{time_text}'")

    hour = int(match.group("hour"))
    minute = int(match.group("minute") or 0)
    suffix = (match.group("suffix") or "").replace(".", "")

    if minute > 59:
        raise MeetingTimeError(f"Invalid meeting time '{time_text}'")

    if suffix in ("am", "pm"):
        if not 1 <= hour <= 12:
            raise MeetingTimeError(f"Invalid meeting time '{time_text}'")
        hour = hour % 12 + (12 if suffix == "pm" else 0)
    elif suffix == "baje":
        # Hinglish "4 baje" carries no AM/PM. For meetings, 8-11 reads as morning
        # and 12-7 as afternoon/evening. The user sees the resolved time before
        # confirming, so a misread is caught before any invite is sent.
        if not 1 <= hour <= 12:
            raise MeetingTimeError(f"Invalid meeting time '{time_text}'")
        if hour == 12 or hour <= 7:
            hour = 12 if hour == 12 else hour + 12
    elif (
        13 <= hour <= 23
        or (hour == 0 and match.group("minute"))
        or (match.group("minute") and match.group("hour").startswith("0"))
    ):
        pass  # Unambiguous 24-hour time such as "16:00" or "08:30".
    else:
        raise MeetingTimeError(f"Is '{time_text}' in the morning or the evening?")

    if hour > 23:
        raise MeetingTimeError(f"Invalid meeting time '{time_text}'")
    return time(hour, minute)


def resolve_meeting_start(
    date_text: str | None,
    time_text: str | None,
    tz_name: str | None = None,
    now: datetime | None = None,
) -> datetime:
    """Return the meeting start as an aware datetime in the given timezone."""
    tz = get_timezone(tz_name)
    current = (now or datetime.now(tz)).astimezone(tz)

    if not (date_text or "").strip() and not (time_text or "").strip():
        raise MeetingTimeError("The meeting day and time are missing")
    if not (date_text or "").strip() and (time_text or "").strip():
        # "Meeting at 4 pm" with no day means today, while that time is still ahead.
        # The user sees the full date on the card before anything is created.
        today = datetime.combine(current.date(), resolve_meeting_time(time_text), tzinfo=tz)
        if today > current:
            return today
        raise MeetingTimeError("The meeting date is missing (that time has passed today)")

    start = datetime.combine(
        resolve_meeting_date(date_text, current.date()),
        resolve_meeting_time(time_text),
        tzinfo=tz,
    )
    if start <= current:
        raise MeetingTimeError("That meeting time has already passed")
    return start


def format_meeting_start(start: datetime) -> str:
    """Human-readable start, e.g. 'Wed 17 Dec 2026 at 4:00 PM IST'."""
    hour = start.strftime("%I").lstrip("0")
    return f"{start:%a %d %b %Y} at {hour}:{start:%M %p} {start.tzname()}"
