"""Bring a spoken command into the Latin-script form the command parsers understand.

Android speech recognition in Hindi writes Devanagari ("कल सुबह 6 बजे का अलार्म लगा दो"),
while the alarm, meeting and calendar parsers match English and Hinglish words. Instead
of doubling every pattern, the words those parsers rely on are mapped to their Hinglish
spelling here, whole words only. Anything not in the table (names, topics, message text)
is left exactly as the user said it.

Only the command parsers use this; the text stored and shown to the user is unchanged.
"""

import re
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

_DEVANAGARI = re.compile(r"[ऀ-ॿ]")
_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")

# A Devanagari word: letters plus their vowel signs and virama.
_WORD = re.compile(r"[ऀ-ॣॱ-ॿ]+")

_WORDS = {
    # nouns the parsers look for
    "अलार्म": "alarm",
    "अलार्मस": "alarms",
    "टाइमर": "timer",
    "मीटिंग": "meeting",
    "मिटिंग": "meeting",
    "मीटिंग्स": "meetings",
    "कॉल": "call",
    "इवेंट": "event",
    "कैलेंडर": "calendar",
    "कैलेंडार": "calendar",
    "कैलेण्डर": "calendar",
    "इनवाइट": "invite",
    "इन्वाइट": "invite",
    "इनविटेशन": "invitation",
    "इन्विटेशन": "invitation",
    "ईमेल": "email",
    "मेल": "mail",
    "रिमाइंडर": "reminder",
    # verbs
    "सेट": "set",
    "शेड्यूल": "schedule",
    "शेड्यूल्ड": "scheduled",
    "शेड्युल": "schedule",
    "रीशेड्यूल": "reschedule",
    "कैंसिल": "cancel",
    "कैंसल": "cancel",
    "डिलीट": "delete",
    "ऐड": "add",
    "एड": "add",
    "बुक": "book",
    "फिक्स": "fix",
    "क्रिएट": "create",
    "कर": "kar",
    "करो": "karo",
    "करदो": "kardo",
    "करना": "karna",
    "करें": "karen",
    "कीजिए": "kijiye",
    "दो": "do",
    "दे": "de",
    "देना": "dena",
    "दें": "den",
    "दीजिए": "dijiye",
    "दीजिये": "dijiye",
    "लगा": "laga",
    "लगाओ": "lagao",
    "लगाना": "lagana",
    "लगादो": "lagado",
    "रख": "rakh",
    "रखो": "rakho",
    "रखना": "rakhna",
    "डाल": "daal",
    "डालो": "daalo",
    "भेज": "bhej",
    "भेजो": "bhejo",
    "भेजना": "bhejna",
    "उठा": "utha",
    "उठाना": "uthana",
    "जगा": "jaga",
    "जगाना": "jagana",
    "बंद": "band",
    "हटा": "hata",
    "हटाओ": "hatao",
    "दिखा": "dikha",
    "दिखाओ": "dikhao",
    "बदल": "badal",
    "बदलो": "badlo",
    # days and times
    "आज": "aaj",
    "कल": "kal",
    "परसों": "parso",
    "सुबह": "subah",
    "शाम": "shaam",
    "रात": "raat",
    "दोपहर": "dopahar",
    "बजे": "baje",
    "बज": "baj",
    "मिनट": "minute",
    "घंटे": "ghante",
    "घंटा": "ghanta",
    "घंटों": "ghanton",
    "सेकंड": "second",
    "साढ़े": "saade",
    "सवा": "sava",
    "पौने": "paune",
    "डेढ़": "dedh",
    "ढाई": "dhai",
    "एएम": "am",
    "पीएम": "pm",
    "रोज़": "roz",
    "रोज": "roz",
    "सोमवार": "somvar",
    "मंगलवार": "mangalvar",
    "बुधवार": "budhvar",
    "गुरुवार": "guruvar",
    "शुक्रवार": "shukravar",
    "शनिवार": "shanivar",
    "रविवार": "ravivar",
    # connecting words the patterns use
    "का": "ka",
    "की": "ki",
    "के": "ke",
    "को": "ko",
    "में": "mein",
    "मे": "me",
    "से": "se",
    "लिए": "liye",
    "लिये": "liye",
    "साथ": "saath",
    "वाली": "wali",
    "वाला": "wala",
    "और": "aur",
    "मुझे": "mujhe",
    "मेरा": "mera",
    "मेरी": "meri",
    "मेरे": "mere",
    "है": "hai",
    "हैं": "hain",
    "क्या": "kya",
    "प्लीज": "please",
    "प्लीज़": "please",
}


def romanize_command(text: str) -> str:
    """The text with known Devanagari command words in Hinglish and digits in 0-9.

    Text with no Devanagari is returned unchanged.
    """
    if not text or not _DEVANAGARI.search(text):
        return text
    text = text.translate(_DIGITS)
    return _WORD.sub(lambda m: _WORDS.get(m.group(0), m.group(0)), text)


# --- one word, either script --------------------------------------------------------------

# Consonant sounds, with aspiration and nukta dropped: "चुटिया" and "chutiya" both
# become "cty", so a word the user said in Devanagari is recognised when Gemini writes
# it in Latin letters (and the other way round).
_SOUND_CONSONANTS = {
    "क": "k", "ख": "k", "ग": "g", "घ": "g", "ङ": "n", "च": "c", "छ": "c", "ज": "j",
    "झ": "j", "ञ": "n", "ट": "t", "ठ": "t", "ड": "d", "ढ": "d", "ण": "n", "त": "t",
    "थ": "t", "द": "d", "ध": "d", "न": "n", "प": "p", "फ": "f", "ब": "b", "भ": "b",
    "म": "m", "य": "y", "र": "r", "ल": "l", "ळ": "l", "व": "v", "श": "s", "ष": "s",
    "स": "s", "ह": "h", "\u0958": "k", "\u0959": "k", "\u095a": "g", "\u095b": "j",
    "\u095c": "d", "\u095d": "d", "\u095e": "f", "\u095f": "y", "ं": "n", "ँ": "n",
}  # fmt: skip
_LATIN_SOUNDS = (
    ("cch", "ch"), ("chh", "\0"), ("ch", "\0"), ("c", "k"), ("\0", "c"), ("sh", "s"), ("kh", "k"),
    ("gh", "g"), ("jh", "j"), ("th", "t"), ("dh", "d"), ("ph", "f"), ("bh", "b"),
    ("w", "v"), ("z", "j"), ("q", "k"), ("x", "ks"),
)  # fmt: skip


def sound_key(word: str) -> str:
    """The word's consonant sounds, the same for its Devanagari and Hinglish spelling.

    Vowels are left out (spellings of them vary too much), as is a final nasal
    ("मैं"/"main", "नहीं"/"nahi"). Empty for a word with no consonant.
    """
    word = (word or "").lower()
    if _DEVANAGARI.search(word):
        key = "".join(_SOUND_CONSONANTS.get(ch, "") for ch in word)
    else:
        key = word
        for spelled, sound in _LATIN_SOUNDS:
            key = key.replace(spelled, sound)
        key = "".join(ch for ch in key if ch.isalpha() and ch not in "aeiouy" or ch == "y")
    key = re.sub(r"(.)\1+", r"\1", key)
    return key[:-1] if key.endswith("n") else key


_NAME_CONSONANTS = {
    "क": "k", "ख": "kh", "ग": "g", "घ": "gh", "ङ": "n", "च": "ch", "छ": "chh", "ज": "j",
    "झ": "jh", "ञ": "n", "ट": "t", "ठ": "th", "ड": "d", "ढ": "dh", "ण": "n", "त": "t",
    "थ": "th", "द": "d", "ध": "dh", "न": "n", "प": "p", "फ": "ph", "ब": "b", "भ": "bh",
    "म": "m", "य": "y", "र": "r", "ल": "l", "ळ": "l", "व": "v", "श": "sh", "ष": "sh",
    "स": "s", "ह": "h", "\u0958": "q", "\u0959": "kh", "\u095a": "g", "\u095b": "z",
    "\u095c": "d", "\u095d": "dh", "\u095e": "f", "\u095f": "y",
}  # fmt: skip
_NAME_VOWELS = {
    "अ": "a", "आ": "a", "इ": "i", "ई": "i", "उ": "u", "ऊ": "u", "ए": "e", "ऐ": "ai",
    "ओ": "o", "औ": "au", "ऋ": "ri", "ऑ": "o", "ऍ": "e",
}  # fmt: skip
_NAME_SIGNS = {
    "ा": "a", "ि": "i", "ी": "i", "ु": "u", "ू": "u", "े": "e", "ै": "ai", "ो": "o",
    "ौ": "au", "ृ": "ri", "ॉ": "o", "ॅ": "e",
}  # fmt: skip
_VIRAMA = "्"
_NUKTA = "़"
# A consonant written with a separate nukta sign ("ज" + "़") is the same letter as the
# single character for it ("ज़").
_WITH_NUKTA = {
    "क": "\u0958", "ख": "\u0959", "ग": "\u095a", "ज": "\u095b", "ड": "\u095c",
    "ढ": "\u095d", "फ": "\u095e", "य": "\u095f",
}  # fmt: skip


def transliterate_name(word: str) -> str:
    """A Devanagari name the way a phone saves it in English: "साहिल" -> "Sahil".

    Each consonant carries its inherent "a" unless a vowel sign or virama follows, and a
    word never ends in it ("राहुल" -> "Rahul", not "Rahula"). Latin text is unchanged.
    """
    if not _DEVANAGARI.search(word or ""):
        return word
    for base, composed in _WITH_NUKTA.items():
        word = word.replace(base + _NUKTA, composed)
    chars = [c for c in word if c != _NUKTA]
    out: list[str] = []
    for i, ch in enumerate(chars):
        nxt = chars[i + 1] if i + 1 < len(chars) else None
        if ch in _NAME_CONSONANTS:
            out.append(_NAME_CONSONANTS[ch])
            # The inherent "a": not before a vowel sign or virama, never at the end.
            if nxt is not None and nxt not in _NAME_SIGNS and nxt != _VIRAMA:
                out.append("a")
        elif ch in _NAME_VOWELS:
            out.append(_NAME_VOWELS[ch])
        elif ch in _NAME_SIGNS:
            out.append(_NAME_SIGNS[ch])
        elif ch in ("ं", "ँ"):
            out.append("n")
    name = "".join(out)
    return name[:1].upper() + name[1:]


# Something a reply to "what time?" / "which day?" / "what's their email?" would contain.
_DETAIL_CUE = re.compile(
    r"\d|@|\b(?:am|pm|a\.m\.|p\.m\.|subah|subha|subh|shaam|sham|raat|dopahar|morning|evening|"
    r"night|afternoon|noon|today|tomorrow|tonight|aaj|kal|parso|monday|tuesday|wednesday|"
    r"thursday|friday|saturday|sunday|baje|hours?|minutes?|mins?|ghante|ghanta|minat|"
    r"one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\b",
    re.IGNORECASE,
)
# "Don't invite anyone, just put it on my calendar."
NO_INVITE = re.compile(
    r"\b(?:just\s+me|only\s+me|only\s+for\s+me|just\s+for\s+me|no\s+one|nobody|"
    r"skip(?:\s+(?:the\s+)?invites?)?|don'?t\s+invite|without\s+(?:inviting|him|her|them)|"
    r"sirf\s+(?:mere|mera|main|mai|mujhe)|bas\s+(?:mere|mera|main)|mere\s+liye\s+hi|"
    r"invite\s+mat|kisi\s+ko\s+(?:mat|nahi)|koi\s+nahi|akele)\b",
    re.IGNORECASE,
)
_MAX_REPLY_WORDS = 12
# How many answers in a row Raghvi will collect for one request.
_MAX_ANSWERS = 5
FOLLOW_UP_WINDOW = timedelta(minutes=15)


def is_answer(text: str) -> bool:
    """A short message that could answer a question about a missing detail."""
    answer = romanize_command(text or "")
    if not answer.strip() or len(answer.split()) > _MAX_REPLY_WORDS:
        return False
    return bool(_DETAIL_CUE.search(answer) or NO_INVITE.search(answer))


def is_incomplete(text: str) -> bool:
    """True when this alarm, timer, meeting, calendar event or reschedule request still
    lacks something Raghvi needs before it can be done."""
    from app.core.config import get_settings
    from app.services.calendar_commands import parse_calendar_command
    from app.services.device_commands import parse_device_command
    from app.services.meeting_request import parse_meeting_request
    from app.services.meeting_time import MeetingTimeError, resolve_meeting_start

    device = parse_device_command(text)
    if device is not None:
        return device.kind == "needs_detail"
    calendar = parse_calendar_command(text)
    if calendar is not None:
        return calendar.kind == "reschedule" and not (
            calendar.new_time or calendar.new_date or calendar.shift_minutes is not None
        )
    meeting = parse_meeting_request(text)
    if meeting is None:
        return False
    try:
        resolve_meeting_start(meeting["date"], meeting["time"], get_settings().meeting_timezone)
    except MeetingTimeError:
        return True
    unresolved = len(meeting["people"]) > len(meeting["attendees"])
    return unresolved and not NO_INVITE.search(text)


def pending_request_text(earlier_messages: list[str], reply: str) -> str | None:
    """The request plus every answer given so far, when ``reply`` answers Raghvi's
    question about it, else None.

    ``earlier_messages`` are the user's previous messages, newest first. Walking back,
    each one must be another answer until the request itself is reached, and the
    request must still have been incomplete before ``reply`` — so Raghvi keeps asking
    across as many turns as it takes, but a finished request is never run again.
    """
    if not is_answer(reply):
        return None
    answers: list[str] = []
    for earlier in earlier_messages[: _MAX_ANSWERS + 1]:
        if _is_command(earlier):
            so_far = " ".join([earlier.strip(), *reversed(answers)])
            if not is_incomplete(so_far):
                return None
            # "reschedule my call with Rahul" + "5 pm": the answer is the new time.
            joiner = " to " if _is_reschedule(so_far) else " "
            return f"{so_far}{joiner}{reply.strip()}"
        if not is_answer(earlier):
            return None  # the conversation moved on
        answers.append(earlier.strip())
    return None


def _is_reschedule(text: str) -> bool:
    from app.services.calendar_commands import parse_calendar_command

    command = parse_calendar_command(text)
    return command is not None and command.kind == "reschedule"


def follow_up_text(previous_user_message: str | None, reply: str) -> str | None:
    """``pending_request_text`` for a single previous message."""
    if not previous_user_message:
        return None
    return pending_request_text([previous_user_message], reply)


_SAY_LEAD = re.compile(
    r"^(?:(?:haan|han|hn|ok|okay|yes)[\s,]+)?(?:(?:bol|keh|kah|likh|bata)\s*do|tell\s+(?:him|her|them)|"
    r"say|message\s+(?:hai|ye|yeh|is)|likho)\s*(?:ki|ke|that)?[\s:,-]*",
    re.IGNORECASE,
)
_MAX_MESSAGE_WORDS = 60


def whatsapp_message_answer(previous_user_message: str | None, reply: str) -> str | None:
    """ "Rahul ko whatsapp karo" then "bol do ki main late hoon": the request with the
    user's words for the message, so the draft holds exactly what they said."""
    from app.services.whatsapp_commands import parse_whatsapp_command

    words = (reply or "").strip()
    if not previous_user_message or not words or words.endswith("?"):
        return None
    if len(words.split()) > _MAX_MESSAGE_WORDS:
        return None
    asked = parse_whatsapp_command(previous_user_message)
    if asked is None or asked.kind != "needs_detail" or not asked.contact:
        return None
    words = _SAY_LEAD.sub("", words).strip(" \"'“”")
    if len(words) < 2:
        return None
    return f"{previous_user_message.strip()} ki {words}"


def _is_command(text: str) -> bool:
    from app.services.calendar_commands import parse_calendar_command
    from app.services.communication_service import CommunicationService
    from app.services.device_commands import parse_device_command
    from app.services.whatsapp_commands import parse_whatsapp_command

    return bool(
        parse_device_command(text)
        or parse_calendar_command(text)
        or parse_whatsapp_command(text)
        or CommunicationService.parse_communication_intent(text)
    )


async def command_text_for(message: str, user_id: str, session: AsyncSession) -> str:
    """The text the command parsers should read for this chat turn.

    Normally the message itself. When the message answers Raghvi's question about a
    request still missing details ("subah", "kal 4 baje", "rahul@x.com", "sirf mere
    liye"), it is that request plus all the answers so far, so it can now go ahead —
    or Raghvi asks for whatever is still missing.
    """
    if _is_command(message):
        return message  # a new request replaces any unfinished one
    from app.models.conversation import Conversation
    from app.models.message import Message

    since = datetime.now(UTC).replace(tzinfo=None) - FOLLOW_UP_WINDOW
    rows = (
        await session.execute(
            select(Message.content)
            .join(Conversation, Conversation.id == Message.conversation_id)
            .where(
                Conversation.user_id == str(user_id),
                Message.role == "user",
                Message.created_at >= since,
            )
            .order_by(Message.created_at.desc())
            .limit(_MAX_ANSWERS + 1)
        )
    ).all()
    earlier = [r[0] for r in rows]
    if earlier and earlier[0] == message:
        earlier = earlier[1:]  # the message itself, if it was already saved
    pending = pending_request_text(earlier, message)
    if pending:
        return pending
    whatsapp = whatsapp_message_answer(earlier[0] if earlier else None, message)
    if whatsapp:
        return whatsapp
    from app.services.email_lookup import email_question_before, is_short_follow_up

    # "Kis company se aayi?" right after "koi nayi mail hai?": look at the inbox again,
    # so the answer comes from the real mail, not from memory or a guess.
    if is_short_follow_up(message):
        return email_question_before(earlier) or message
    return message
