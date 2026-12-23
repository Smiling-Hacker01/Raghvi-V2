"""Recognise alarm and timer requests and turn them into phone actions.

Alarms and timers live on the phone, in its Clock app — never in our database. The
backend only works out *what* was asked (time, repeat days, label, duration) and hands
the phone a ``device_action`` to run through Android's ``AlarmClock`` intents. The reply
is told the phone is doing it, never that it is already done: only the phone can confirm.

Wall-clock times are sent as hour/minute and relative alarms as ``in_minutes``, so the
phone resolves them in its own timezone.

English and Hinglish are understood ("6:30 am ka alarm laga do", "10 minute ka timer").
An hour with no AM/PM cue ("6 baje") is not guessed: Raghvi asks.
"""

import re
from dataclasses import dataclass, field
from typing import Any

# --- vocabulary ------------------------------------------------------------------------

_ALARM_WORD = r"(?:alarms?|अलार्म)"
_TIMER_WORD = r"(?:timers?|टाइमर|countdown)"
_WAKE_ME = (
    r"(?:wake\s+me(?:\s+up)?|uth(?:a|aa)\s*(?:dena|do|dijiye|dijie)|"
    r"jaga\s*(?:dena|do|dijiye|dijie))"
)

_SET_VERB = (
    r"(?:set|put|create|add|make|start|schedule|keep|laga|lagao|lagado|lagana|lagaana|"
    r"laga\s*do|laga\s*dena|laga\s*dijiye|rakh|rakho|rakh\s*do|rakhna|chalu|chala|chalao|"
    r"shuru|kar\s*do|kardo|karna|लगा|लगाओ|लगा\s*दो|रख\s*दो)"
)
_CANCEL_VERB = (
    r"(?:cancel|delete|remove|turn\s+off|switch\s+off|disable|stop|dismiss|clear|"
    r"hata|hatao|hata\s*do|band|bandh|बंद|हटा)"
)
_SHOW_VERB = r"(?:show|list|open|see|check|dikha|dikhao|dikha\s*do|kholo|khol\s*do|दिखा)"
_UPDATE_VERB = r"(?:change|update|edit|move|shift|reschedule|badal|badlo|badal\s*do)"
_POLITE = (
    r"(?:can\s+you|could\s+you|would\s+you|will\s+you|please|plz|"
    r"sakti|sakte|sakoge|sakogi|dogi|doge)"
)
# Questions about alarms rather than requests to act on one.
_QUESTION_ABOUT = (
    r"(?:\bwhy\b|\bkyun\b|\bkyon\b|\bdid\b|\bdidn'?t\b|\bwasn'?t\b|"
    r"\bhow\s+(?:do|does|to)\b|\bkaise\b|\bwhat\s+is\s+an?\b)"
)
# Asking whether an alarm exists ("kya mera alarm laga hai?"), even with a set-verb in it.
_STATE_QUESTION = (
    r"(?:\bkya\s+(?:mera|meri|koi)\b.*\b(?:hai|he|h)\b\??$|\bdo\s+i\s+have\b|"
    r"\bis\s+(?:there|my)\b|\bwhat\s+time\s+is\b)"
)
# Telling a story about an alarm rather than asking for one.
_NARRATIVE = (
    r"(?:\byesterday\b|\blast\s+night\b|\bearlier\b|\bago\b|\bforgot\b|"
    r"\bi\s+(?:had\s+)?set\b|\bi'?ve\s+set\b|\bwent\s+off\b|\brang\b)"
)
_STATUS_QUERY = (
    r"(?:what\s+time|when|which|kab|kitne\s+baje|kaun\s*s[ae]|konsa|kaunsa|any|"
    r"kya\s+(?:mera|koi)|do\s+i\s+have|is\s+there)"
)

_NUMBER_WORDS = {
    "a": 1,
    "an": 1,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "fifteen": 15,
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "forty-five": 45,
    "fifty": 50,
    "sixty": 60,
    "ninety": 90,
    "ek": 1,
    "do": 2,
    "teen": 3,
    "char": 4,
    "chaar": 4,
    "paanch": 5,
    "panch": 5,
    "chhe": 6,
    "che": 6,
    "saat": 7,
    "aath": 8,
    "nau": 9,
    "das": 10,
    "pandrah": 15,
    "bees": 20,
    "tees": 30,
    "chalis": 40,
    "chaalis": 40,
    "pachaas": 50,
    "pachas": 50,
}
# Fractional quantities spoken as words.
_FRACTION_WORDS = {
    "half": 0.5,
    "aadha": 0.5,
    "aadhe": 0.5,
    "adha": 0.5,
    "dedh": 1.5,
    "derh": 1.5,
    "dhai": 2.5,
    "dhaai": 2.5,
    "quarter": 0.25,
}
_QUANTITY = (
    r"(\d+(?:\.\d+)?|"
    + "|".join(
        sorted((re.escape(w) for w in {**_NUMBER_WORDS, **_FRACTION_WORDS}), key=len, reverse=True)
    )
    + r")"
)
_UNIT_SECONDS = [
    (r"(?:hours?|hrs?|h|ghante|ghanta|ghanton|घंटे|घंटा)", 3600),
    (r"(?:minutes?|mins?|m|minat|minute|मिनट)", 60),
    (r"(?:seconds?|secs?|s|sec|second|सेकंड)", 1),
]
_DURATION_PART = re.compile(
    r"(?<![\w.])" + _QUANTITY + r"\s*(?:an?\s+)?(" + "|".join(u for u, _ in _UNIT_SECONDS) + r")\b",
    re.IGNORECASE,
)

# Calendar day numbers as Android's java.util.Calendar uses them (SUNDAY = 1).
_DAY_NUMBERS = {
    "sunday": 1,
    "monday": 2,
    "tuesday": 3,
    "wednesday": 4,
    "thursday": 5,
    "friday": 6,
    "saturday": 7,
    "ravivar": 1,
    "itwar": 1,
    "itvaar": 1,
    "somvar": 2,
    "somwar": 2,
    "mangalvar": 3,
    "mangalwar": 3,
    "budhvar": 4,
    "budhwar": 4,
    "guruvar": 5,
    "guruwar": 5,
    "brihaspativar": 5,
    "shukravar": 6,
    "shukrawar": 6,
    "shanivar": 7,
    "shaniwar": 7,
}
_DAY_NAMES = {1: "Sun", 2: "Mon", 3: "Tue", 4: "Wed", 5: "Thu", 6: "Fri", 7: "Sat"}

MAX_TIMER_SECONDS = 24 * 3600  # Android AlarmClock.EXTRA_LENGTH accepts 1..86400


# --- result ----------------------------------------------------------------------------


@dataclass
class DeviceCommand:
    """A recognised alarm/timer request.

    ``kind`` is one of ``set_alarm``, ``set_timer``, ``show_alarms``, ``dismiss_alarm``,
    ``dismiss_timer`` or ``needs_detail`` (asked for something we must not guess).
    """

    kind: str
    parameters: dict[str, Any] = field(default_factory=dict)
    summary: str = ""
    question: str | None = None  # for needs_detail: what to ask the user

    @property
    def is_action(self) -> bool:
        return self.kind != "needs_detail"

    def action_dict(self) -> dict[str, Any] | None:
        """Payload for the app, in the same shape as other action proposals."""
        if not self.is_action:
            return None
        return {
            "action_type": self.kind,
            "parameters": dict(self.parameters),
            "description": self.summary,
            "status": "device_pending",
        }

    def prompt_context(self) -> str:
        """Ground truth for the reply: what the phone is about to do, never 'it is done'."""
        if self.kind == "needs_detail":
            return (
                "[DEVICE ACTION: NEEDS DETAIL]\n"
                f"{self.question}\n"
                "Nothing has been set. Ask exactly this, briefly; do not say an alarm or "
                "timer is set. Once they answer, you will set it on their phone, so keep "
                "asking until you have it, and never tell them to set it themselves."
            )
        doing = {
            "set_alarm": f"ask the phone's Clock app to set an alarm: {self.summary}",
            "set_timer": f"ask the phone's Clock app to start a timer: {self.summary}",
            "show_alarms": "open the alarm list in the phone's Clock app"
            + (f" ({self.summary})" if self.summary else ""),
            "dismiss_alarm": f"ask the phone's Clock app to turn off the alarm: {self.summary}",
            "dismiss_timer": "ask the phone's Clock app to stop the running timer",
            "call_contact": (
                f"open their WhatsApp chat with {self.summary.removesuffix(' on WhatsApp')} "
                "so they can tap the call button"
                if self.parameters.get("via") == "whatsapp"
                else f"find {self.summary} in their contacts and call after a 3-second "
                "countdown they can cancel (it asks which one if several match)"
            ),
            "open_app": f"open the {self.summary} app, if it is installed",
        }[self.kind]
        if self.kind in ("call_contact", "open_app"):
            return (
                f"[DEVICE ACTION: {self.kind.upper()}]\n"
                f"Right after this reply, the user's phone will {doing}.\n"
                "Only the phone can confirm the result, and it shows it on screen. Say in one "
                "short line that you are doing it on their phone now (e.g. 'Adarsh ko call "
                "laga rahi hoon', 'YouTube khol rahi hoon'); never say the call connected or "
                "the app is open, and never say you can't make calls or open apps."
            )
        return (
            f"[DEVICE ACTION: {self.kind.upper()}]\n"
            f"Right after this reply, the user's phone will {doing}.\n"
            "Only the phone can confirm the result, and it will show it on screen. Say you "
            "are doing it on their phone now (e.g. 'setting it on your phone'); never say "
            "it is already set, started or deleted, and do not invent other alarms."
        )


# --- parsing helpers -------------------------------------------------------------------


def _has(pattern: str, text: str) -> bool:
    return re.search(pattern, text, re.IGNORECASE) is not None


def _quantity(token: str) -> float:
    token = token.lower()
    if token in _FRACTION_WORDS:
        return _FRACTION_WORDS[token]
    if token in _NUMBER_WORDS:
        return float(_NUMBER_WORDS[token])
    return float(token)


def parse_duration_seconds(text: str) -> int | None:
    """Sum every "<n> <unit>" in the text: "1 hour 30 minutes" -> 5400. None if absent."""
    total = 0.0
    found = False
    for m in _DURATION_PART.finditer(text):
        qty_token, unit_token = m.group(1), m.group(2)
        # A one-letter unit only follows a number ("2h", "10 m"): "saath" (with) is not
        # "saat h" (7 hours) and "teens" is not "teen s".
        if len(unit_token) == 1 and not qty_token[0].isdigit():
            continue
        # "do" is also an English verb and a Hindi request word ("laga do"): only count
        # it as "two" when a unit follows directly.
        for unit_re, seconds in _UNIT_SECONDS:
            if re.fullmatch(unit_re, unit_token, re.IGNORECASE):
                total += _quantity(qty_token) * seconds
                found = True
                break
    # "half an hour" / "aadha ghanta" without an explicit number before "an".
    if not found and _has(r"\bhalf\s+an?\s+hour\b", text):
        return 1800
    if not found and _has(r"\bquarter\s+of\s+an\s+hour\b", text):
        return 900
    if not found and _has(r"\ban?\s+hour\b", text):
        return 3600
    if not found and _has(r"\ban?\s+minute\b", text):
        return 60
    return int(round(total)) if found else None


@dataclass
class _ClockTime:
    hour: int | None = None  # 0-23 when resolved
    minute: int = 0
    raw_hour: int | None = None  # the hour as said, when AM/PM is unknown
    ambiguous: bool = False


_PERIOD_AM = r"(?:a\.?m\.?|morning|subah|subha|subh|subeh|savere|sawere|सुबह|in\s+the\s+morning)"
_PERIOD_NOON = r"(?:dopahar|dopehar|afternoon|दोपहर)"
_PERIOD_PM = r"(?:p\.?m\.?|evening|shaam|sham|शाम|in\s+the\s+evening|tonight|aaj\s+raat)"
_PERIOD_NIGHT = r"(?:night|raat|रात|at\s+night)"


def _apply_period(hour: int, text: str) -> int | None:
    """Resolve a 1-12 hour with AM/PM cues in the text. None when no cue is present."""
    if _has(rf"\b{_PERIOD_AM}", text) or _has(r"\d\s*(?:am|a\.m\.)", text):
        return 0 if hour == 12 else hour
    if _has(rf"\b{_PERIOD_NOON}", text):
        return hour if hour == 12 else hour + 12 if hour <= 6 else hour
    if _has(rf"\b{_PERIOD_PM}", text) or _has(r"\d\s*(?:pm|p\.m\.)", text):
        return 12 if hour == 12 else hour + 12
    if _has(rf"\b{_PERIOD_NIGHT}", text):
        if hour == 12:
            return 0
        return hour if hour <= 4 else hour + 12  # "raat 2 baje" is 2 AM, "raat 10" is 10 PM
    return None


_HOUR_WORDS = {
    "ek": 1, "one": 1, "do": 2, "two": 2, "teen": 3, "three": 3, "char": 4, "chaar": 4,
    "four": 4, "paanch": 5, "panch": 5, "five": 5, "chhe": 6, "chhah": 6, "chah": 6,
    "che": 6, "chhey": 6, "six": 6, "saat": 7, "seven": 7, "aath": 8, "aatth": 8,
    "eight": 8, "nau": 9, "nine": 9, "das": 10, "dus": 10, "ten": 10, "gyarah": 11,
    "gyaarah": 11, "eleven": 11, "barah": 12, "baarah": 12, "twelve": 12,
}  # fmt: skip
_HOUR_WORD = "|".join(sorted(_HOUR_WORDS, key=len, reverse=True))


def _hour_words_to_digits(t: str) -> str:
    """ "saade chhe baje" -> "saade 6 baje", "seven am" -> "7 am". Only next to a clock
    word, so "laga do" or "do minute" are left alone."""
    t = re.sub(
        rf"\b(saade|sadhe|saadhe|sava|sawa|paune|pone)\s+({_HOUR_WORD})\b",
        lambda m: f"{m.group(1)} {_HOUR_WORDS[m.group(2)]}",
        t,
    )
    return re.sub(
        rf"\b({_HOUR_WORD})\s+(?=(?:baje|bje|a\.?m\.?|p\.?m\.?|o'?clock)(?!\w))",
        lambda m: f"{_HOUR_WORDS[m.group(1)]} ",
        t,
    )


def parse_clock_time(text: str) -> _ClockTime | None:
    """Find a wall-clock time. Returns None when no time is mentioned."""
    t = _hour_words_to_digits(text.lower())
    hour: int | None = None
    minute = 0
    explicit_24h = False

    # "saade 6" (6:30), "sava 6" (6:15), "paune 7" (6:45), "dhai baje" (2:30), "dedh baje" (1:30)
    m = re.search(r"\b(saade|sadhe|saadhe|sava|sawa|paune|pone)\s+(\d{1,2})\b", t)
    if m:
        base = int(m.group(2))
        word = m.group(1)
        if word in ("saade", "sadhe", "saadhe"):
            hour, minute = base, 30
        elif word in ("sava", "sawa"):
            hour, minute = base, 15
        else:
            hour, minute = (base - 1) % 12 or 12, 45
    elif re.search(r"\b(dhai|dhaai)\s+baje\b", t):
        hour, minute = 2, 30
    elif re.search(r"\b(dedh|derh)\s+baje\b", t):
        hour, minute = 1, 30
    else:
        m = re.search(r"(?<![\d:])(\d{1,2})[:.](\d{2})(?!\d)", t)
        if m:
            hour, minute = int(m.group(1)), int(m.group(2))
            explicit_24h = m.group(1).startswith("0") or hour >= 13 or hour == 0
        else:
            m = re.search(
                r"(?<![\d:.])(\d{1,2})\s*(?=(?:a\.?m\.?|p\.?m\.?|baje|o'?clock|बजे)(?!\w))", t
            )
            if not m:
                # "at 6", "for 7" followed by a period cue: "at 6 in the morning", "subah 6"
                m = re.search(
                    rf"(?:\b(?:at|for|by)\s+|\b{_PERIOD_AM}\s+|\b{_PERIOD_PM}\s+|"
                    rf"\b{_PERIOD_NOON}\s+|\b{_PERIOD_NIGHT}\s+)(\d{{1,2}})(?![\d:.]|\s*(?:min|hour|ghant|sec|minat))",
                    t,
                )
            if m:
                hour = int(m.group(1))

    if hour is None:
        return None
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    if explicit_24h or hour >= 13 or hour == 0:
        return _ClockTime(hour=hour, minute=minute)
    resolved = _apply_period(hour, t)
    if resolved is None:
        return _ClockTime(minute=minute, raw_hour=hour, ambiguous=True)
    return _ClockTime(hour=resolved, minute=minute)


def parse_repeat_days(text: str) -> list[int]:
    """Repeat days as java.util.Calendar numbers (SUNDAY=1). Empty for a one-off alarm."""
    t = text.lower()
    if _has(r"\b(?:every\s*day|everyday|daily|roz|rozana|roj|har\s+din|har\s+roz|रोज़?)\b", t):
        return [1, 2, 3, 4, 5, 6, 7]
    if _has(r"\b(?:weekdays?|monday\s+(?:to|se|-)\s+friday|working\s+days)\b", t):
        return [2, 3, 4, 5, 6]
    if _has(r"\b(?:weekends?|saturday\s+(?:and|aur|&)\s+sunday)\b", t):
        return [1, 7]
    # "every monday and friday" repeats on every day named; "mondays" alone also repeats.
    repeating = _has(r"\b(?:every|har|each)\b", t)
    return sorted(
        {
            num
            for name, num in _DAY_NUMBERS.items()
            if _has(rf"\b{name}s\b", t) or (repeating and _has(rf"\b{name}\b", t))
        }
    )


_LABEL_STOP = (
    r"(?:at|on|in|every|each|tomorrow|today|tonight|daily|roz|kal|aaj|the|morning|evening|"
    r"night|subah|shaam|raat|dopahar|alarm|timer|please|plz|me|my|an?|\d)"
)


def parse_label(text: str) -> str | None:
    """A short label: "for gym", "to take medicine", "gym ke liye". None when absent."""
    t = text.strip()
    m = re.search(
        rf"\b(?:for|to|called|named|label(?:ed)?)\s+(?!{_LABEL_STOP}\b)"
        r"([A-Za-z][A-Za-z' ]{1,40}?)"
        r"(?=\s+(?:at|on|in|every|each|tomorrow|today|tonight|daily|for|please)\b|[,.!?]|$)",
        t,
        re.IGNORECASE,
    )
    if m:
        label = m.group(1).strip()
        if not re.fullmatch(r"(?i)(?:wake\s+up|me|it|this|that|set|be)", label):
            return label[:40]
    m = re.search(r"^(.*?)\s+ke\s+liye\b", t, re.IGNORECASE)
    if m:
        # Walk back from "ke liye" and stop at the first time, verb or filler word:
        # "raat 10 baje alarm lagao dawai ke liye" -> "dawai".
        words: list[str] = []
        for word in reversed(m.group(1).split()):
            if re.fullmatch(
                rf"(?i){_LABEL_STOP}|\d\w*|{_ALARM_WORD}|{_TIMER_WORD}|{_SET_VERB}|ka|ki|ke|baje|"
                r"do|dena|dijiye|mujhe|mera|meri|tum|aap|bhi",
                word,
            ):
                break
            words.insert(0, word)
            if len(words) == 3:
                break
        if words:
            return " ".join(words)[:40]
    return None


def _format_time(hour: int, minute: int) -> str:
    suffix = "AM" if hour < 12 else "PM"
    h12 = hour % 12 or 12
    return f"{h12}:{minute:02d} {suffix}"


def format_duration(seconds: int) -> str:
    hours, rem = divmod(seconds, 3600)
    minutes, secs = divmod(rem, 60)
    parts = []
    if hours:
        parts.append(f"{hours} hour" + ("s" if hours != 1 else ""))
    if minutes:
        parts.append(f"{minutes} minute" + ("s" if minutes != 1 else ""))
    if secs:
        parts.append(f"{secs} second" + ("s" if secs != 1 else ""))
    return " ".join(parts) or "0 seconds"


def _describe_days(days: list[int]) -> str:
    if days == [1, 2, 3, 4, 5, 6, 7]:
        return "every day"
    if days == [2, 3, 4, 5, 6]:
        return "weekdays"
    if days == [1, 7]:
        return "weekends"
    return "every " + ", ".join(_DAY_NAMES[d] for d in days)


# --- entry point -----------------------------------------------------------------------

# "remind me to…" / "remember to…" ask for a reminder, not a device action.
_REMINDER_REQUEST = re.compile(
    r"^\s*(?:please\s+|raghvi,?\s+)?(?:remind\s+me|remember\s+to|yaad\s+dila)", re.IGNORECASE
)


def yields_to_memory_or_reminder(text: str) -> bool:
    """An explicit remember/forget or a reminder request outranks other commands, so one
    sentence never triggers two actions ("remember my alarm is at 6" saves a memory; it
    does not also set an alarm)."""
    from app.services.memory.commands import parse_memory_command

    return parse_memory_command(text) is not None or _REMINDER_REQUEST.search(text) is not None


def parse_device_command(message: str) -> DeviceCommand | None:
    """Return the alarm/timer command in ``message``, or None if it is not one."""
    if not message or not message.strip():
        return None
    from app.services.command_text import romanize_command

    message = romanize_command(message)
    text = " ".join(message.strip().split())
    low = text.lower()
    if yields_to_memory_or_reminder(text):
        return None

    mentions_alarm = _has(rf"\b{_ALARM_WORD}|{_ALARM_WORD}", low)
    mentions_timer = _has(rf"\b{_TIMER_WORD}|{_TIMER_WORD}", low)
    wake_me = _has(rf"\b{_WAKE_ME}", low)
    if not (mentions_alarm or mentions_timer or wake_me):
        return None
    if _has(_QUESTION_ABOUT, low) or _has(_NARRATIVE, low):
        return None  # "why didn't my alarm ring?" is a conversation, not a command

    polite = _has(rf"\b{_POLITE}", low)
    set_verb = _has(rf"\b{_SET_VERB}\b", low) or wake_me
    cancel_verb = _has(rf"\b{_CANCEL_VERB}\b", low)
    show_verb = _has(rf"\b{_SHOW_VERB}\b", low)
    update_verb = _has(rf"\b{_UPDATE_VERB}\b", low)
    status_query = (_has(rf"\b{_STATUS_QUERY}\b", low) and not set_verb) or (
        _has(_STATE_QUESTION, low) and not polite
    )

    # --- timers ---
    if mentions_timer and not mentions_alarm:
        if cancel_verb:
            return DeviceCommand(kind="dismiss_timer", summary="stop the running timer")
        seconds = parse_duration_seconds(low)
        if seconds is None:
            if set_verb or polite:
                return DeviceCommand(
                    kind="needs_detail",
                    question="The user wants a timer but did not say for how long. "
                    "Ask how long the timer should be.",
                )
            return None
        if seconds < 1 or seconds > MAX_TIMER_SECONDS:
            return DeviceCommand(
                kind="needs_detail",
                question="The requested timer is longer than the 24 hours the Clock app "
                "allows. Tell the user the limit and ask for a shorter timer, or offer an "
                "alarm instead.",
            )
        label = parse_label(text)
        params: dict[str, Any] = {"seconds": seconds}
        if label:
            params["label"] = label
        summary = format_duration(seconds) + (f" ({label})" if label else "")
        return DeviceCommand(kind="set_timer", parameters=params, summary=summary)

    # --- alarms ---
    if update_verb and mentions_alarm:
        # AlarmClock has no "edit alarm" intent; open the list instead of pretending.
        return DeviceCommand(
            kind="show_alarms",
            parameters={"reason": "edit"},
            summary="alarms can't be edited directly; opening the list so the user can change it",
        )
    if cancel_verb and mentions_alarm:
        when = parse_clock_time(low)
        if when is None or when.ambiguous:
            # Turning off "all alarms" by guesswork is not safe; let the user pick.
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
    if mentions_alarm and (status_query or (show_verb and not set_verb)):
        return DeviceCommand(kind="show_alarms", summary="")

    in_seconds = None
    if _has(r"\b(?:in|after)\s+" + _QUANTITY, low) or _has(
        r"(?:min|minute|minat|ghante|ghanta|hour|hours|sec)\w*\s+(?:baad|bad|mein|me)\b", low
    ):
        in_seconds = parse_duration_seconds(low)
    when = None if in_seconds else parse_clock_time(low)

    if not (set_verb or polite or when or in_seconds):
        return None  # "alarm clock kharidna hai" — mentions an alarm, asks for nothing

    label = parse_label(text)
    days = parse_repeat_days(low)

    if in_seconds:
        minutes = max(1, round(in_seconds / 60))
        if minutes > 24 * 60:
            return DeviceCommand(
                kind="needs_detail",
                question="The user asked for an alarm more than a day away. Ask for the "
                "exact time instead.",
            )
        params = {"in_minutes": minutes}
        if label:
            params["label"] = label
        summary = f"in {format_duration(minutes * 60)}" + (f" ({label})" if label else "")
        return DeviceCommand(kind="set_alarm", parameters=params, summary=summary)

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
