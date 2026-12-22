"""Recognise "call someone" and "open an app" requests and hand them to the phone.

Contacts and installed apps live on the phone and never come to the server. The backend
only works out *who* to call or *which* app to open; the phone finds the contact or the
app, shows a short cancel window before a call, and reports what really happened. The
reply therefore says the phone is doing it, never that it is done.

A call to make later ("kal Adarsh ko call karna hai", "remind me to call mom") is a task,
and talking about a call ("Adarsh ka call aaya tha") is conversation: neither is a call.
"""

import re

from app.services.device_commands import DeviceCommand, yields_to_memory_or_reminder

CALL = "call_contact"
OPEN_APP = "open_app"

_MAX_NAME_WORDS = 4

# Words that put the call later or make it something to remember: a task, not a call now.
_LATER = re.compile(
    r"\b(?:kal|parso|parson|tomorrow|tonight|later|baad|subah|shaam|sham|raat|dopahar|"
    r"morning|evening|night|baje|o'?clock|am|pm|monday|tuesday|wednesday|thursday|friday|"
    r"saturday|sunday|yaad|remind|reminder|task|list|hai|tha|thi|kiya|kia|aaya|aya)\b|"
    r"\b\d{1,2}(?::\d{2})?\s*(?:am|pm|baje)\b",
    re.IGNORECASE,
)

_LEAD = r"^(?:(?:hey|hi|ok|okay)\s+)?(?:raghvi[,!]?\s+)?(?:please\s+|plz\s+|zara\s+|jara\s+|ek\s+)?"
_TAIL = r"(?:\s+(?:jara|zara|na|please|plz|abhi|jaldi|now|toh|to|for\s+me|right\s+now|yaar|yar))*"
_END = r"\s*[.!?।]*$"

_CALL_NOUN = r"(?:call|phone|fone|kol|कॉल|फोन|फ़ोन)"
_CALL_VERB = (
    r"(?:karo|kro|kar\s*do|kardo|krdo|kr\s*do|karna|krna|kare|karein|karo\s*na|kar\s*de|"
    r"karde|krde|kr\s*de|kar\s*dena|kardena|kijiye|kijie|lagao|lgao|laga\s*do|lga\s*do|"
    r"lagado|lagana|lgana|laga\s*de|lagaiye|milao|mila\s*do|milado|mila\s*de)"
)
# "Adarsh ko call karo", "9876543210 pe call lagao", "mummy ko WhatsApp call kar do".
_CALL_HI = re.compile(
    _LEAD
    + r"(?P<who>.+?)\s+(?:ko|pe|par|pr|ke\s+paas)\s+"
    + r"(?:(?P<wa>whatsapp|whats\s*app|wa)\s+(?:(?:pe|par|pr|se)\s+)?)?"
    + _CALL_NOUN
    + r"\s*"
    + _CALL_VERB
    + r"?"
    + _TAIL
    + _END,
    re.IGNORECASE,
)
# "call karo Adarsh ko".
_CALL_HI_FRONT = re.compile(
    _LEAD + _CALL_NOUN + r"\s+" + _CALL_VERB + r"\s+(?P<who>.+?)\s+(?:ko|pe|par)" + _TAIL + _END,
    re.IGNORECASE,
)
# "call Adarsh", "can you call mom on WhatsApp", "dial 9876543210", "ring Rahul".
_CALL_EN = re.compile(
    _LEAD
    + r"(?:(?:can|could|would|will)\s+you\s+(?:please\s+)?)?"
    + r"(?:call|phone|ring|dial)\s+(?:up\s+)?(?:back\s+)?(?P<who>.+?)"
    + r"(?:\s+(?:on|via|using|over)\s+(?P<wa>whatsapp|whats\s*app))?"
    + _TAIL
    + r"\s*[.!?]*$",
    re.IGNORECASE,
)
# Just "call karo" / "call lagao": a call, but to whom?
_CALL_BARE = re.compile(_LEAD + _CALL_NOUN + r"\s*" + _CALL_VERB + _TAIL + _END, re.IGNORECASE)

# Not a person: "call it a day", "call me Raj", "call off the meeting", "what do you call".
_NOT_A_PERSON = {
    "it",
    "me",
    "off",
    "this",
    "that",
    "him",
    "her",
    "them",
    "usko",
    "unko",
    "isko",
    "inko",
    "mujhe",
    "hume",
    "humein",
    "mere",
    "the meeting",
    "a meeting",
    "meeting",
    "a cab",
    "cab",
    "taxi",
    "uber",
    "ola",
    "an ambulance",
}
_POSSESSIVE = re.compile(r"^(?:my|mere|meri|mera|apne|apni|apna|the)\s+", re.IGNORECASE)
# A first word that shows the rest is not a name: "call it a day", "call me Raj", "call off".
_NOT_A_NAME_START = {
    "it",
    "me",
    "off",
    "this",
    "that",
    "him",
    "her",
    "them",
    "us",
    "a",
    "an",
    "karo",
    "kro",
    "kar",
    "kardo",
    "krdo",
    "lagao",
    "lgao",
    "laga",
    "lga",
    "milao",
    "out",
    "in",
    "for",
}
_NUMBER = re.compile(r"^\+?[\d\s()-]{3,20}$")

_OPEN_VERB = (
    r"(?:open|khol|kholo|kholdo|khol\s*do|khol\s*de|khol\s*dena|kholna|kholiye|"
    r"open\s*(?:karo|kro|kar\s*do|kardo|krdo|kr\s*do|karna|krna|kare|kar\s*de|karde|krde|"
    r"kar\s*dena|kardena|kijiye|kijie)|खोलो|खोल\s*दो|ओपन\s*करो)"
)
# "YouTube kholo", "whatsapp open krna jara", "Instagram app open kar do".
_OPEN_HI = re.compile(
    _LEAD + r"(?P<app>.+?)\s+(?:app\s+|ऐप\s+)?(?:ko\s+)?" + _OPEN_VERB + _TAIL + _END,
    re.IGNORECASE,
)
# "open YouTube", "please launch Spotify app".
_OPEN_EN = re.compile(
    _LEAD
    + r"(?:(?:can|could|would|will)\s+you\s+(?:please\s+)?)?(?:open|launch)\s+"
    + r"(?:up\s+)?(?:the\s+|my\s+)?(?P<app>.+?)(?:\s+app)?"
    + _TAIL
    + r"\s*[.!?]*$",
    re.IGNORECASE,
)
# Things people "open" that are not apps, and requests other parts of Raghvi own.
_NOT_AN_APP = {
    "door",
    "darwaza",
    "darvaza",
    "window",
    "khidki",
    "gate",
    "box",
    "bottle",
    "file",
    "link",
    "the link",
    "meeting link",
    "account",
    "bank account",
    "shop",
    "dukan",
    "dukaan",
    "app",
    "it",
    "this",
    "that",
    "isko",
    "usko",
    "alarm",
    "alarms",
    "timer",
    "my alarms",
    "tasks",
    "my tasks",
    "task list",
    "memories",
    "chat",
    "message",
    "messages",
    "mail",
    "email",
    "inbox",
}


def _clean(value: str) -> str:
    return " ".join(value.split()).strip(" ,.\"'“”")


def _who(raw: str) -> str | None:
    who = _POSSESSIVE.sub("", _clean(raw))
    if not who or who.lower() in _NOT_A_PERSON or who.split()[0].lower() in _NOT_A_NAME_START:
        return None
    if _NUMBER.match(who):
        return who
    if len(who.split()) > _MAX_NAME_WORDS or not re.search(r"[^\W\d_]", who):
        return None
    return who


def _call(who: str, via_whatsapp: bool) -> DeviceCommand:
    digits = re.sub(r"[^\d+]", "", who) if _NUMBER.match(who) else ""
    params: dict[str, str] = {"number": digits} if digits else {"contact": who}
    if via_whatsapp:
        params["via"] = "whatsapp"
    summary = who + (" on WhatsApp" if via_whatsapp else "")
    return DeviceCommand(kind=CALL, parameters=params, summary=summary)


def call_command(contact: str | None, number: str | None, via_whatsapp: bool) -> DeviceCommand:
    """A call to [contact] or [number], or a question when neither was said."""
    who = _clean(number or "") or _who(contact or "")
    if not who:
        return DeviceCommand(
            kind="needs_detail",
            question="The user wants to make a phone call but did not say to whom. Ask who "
            "to call.",
        )
    return _call(who, via_whatsapp)


def open_app_command(app: str | None) -> DeviceCommand:
    """Opening [app], or a question when no app was named."""
    name = _clean(app or "")
    if not name or name.lower() in _NOT_AN_APP:
        return DeviceCommand(
            kind="needs_detail",
            question="The user wants to open an app but did not say which. Ask which app.",
        )
    return DeviceCommand(kind=OPEN_APP, parameters={"app": name}, summary=name)


def parse_phone_command(message: str) -> DeviceCommand | None:
    """The call or open-app request in ``message``, or None if it is neither."""
    if not message or not message.strip():
        return None
    from app.services.command_text import romanize_command

    text = " ".join(romanize_command(message).split())
    if yields_to_memory_or_reminder(text):
        return None

    if _CALL_BARE.match(text):
        return call_command(None, None, False)
    for pattern in (_CALL_HI, _CALL_HI_FRONT, _CALL_EN):
        match = pattern.match(text)
        if not match:
            continue
        who_raw = match.group("who")
        if _LATER.search(who_raw) or _LATER.search(text[match.end("who") :]):
            return None  # "kal Adarsh ko call karna hai" is a task
        who = _who(who_raw)
        if who is None:
            return None
        wa = "wa" in match.groupdict() and match.group("wa") is not None
        return _call(who, wa)

    for pattern in (_OPEN_HI, _OPEN_EN):
        match = pattern.match(text)
        if not match:
            continue
        app = _clean(match.group("app"))
        if not app or app.lower() in _NOT_AN_APP or _LATER.search(app):
            return None
        if len(app.split()) > _MAX_NAME_WORDS:
            return None
        return open_app_command(app)
    return None
