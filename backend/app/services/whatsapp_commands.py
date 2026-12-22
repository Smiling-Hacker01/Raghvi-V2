"""Recognise WhatsApp requests ("any message from Rahul?", "Rahul ko bol do ki main late
hoon") and turn them into honest context and a send action the user must confirm.

What Raghvi can see is limited by the platform: there is no supported API that reads a
personal WhatsApp account. She only knows messages the phone captured from WhatsApp
notifications, while notification access was on. Sending also happens on the phone: the
app replies through the notification's reply action when that chat has a live
notification, and otherwise opens WhatsApp with the text filled in for the user to send.

Rules:
- Never invent what to say: the message is the user's own words, or Raghvi asks.
- Never claim a message was sent: the reply only says the draft is ready; the phone reports
  what actually happened.
"""

import re
from dataclasses import dataclass
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

_WHATSAPP = r"(?:whats\s?app|watsapp|whatsap|व्हाट्सएप|व्हाट्सऐप)"
_MESSAGE = r"(?:messages?|msgs?|texts?|मैसेज)"
_SEND_VERB = (
    r"(?:send|reply|respond|write|tell|bhej|bhejo|bhej\s*do|bol|bolo|bol\s*do|"
    r"keh|kaho|keh\s*do|kah\s*do|bata|batao|bata\s*do|jawab|reply\s*kar(?:o|\s*do)?|likh|likho)"
)
_READ_VERB = (
    r"(?:check|read|show|any|new|unread|latest|last|what\s+did|did|padho|padh\s*ke|sunao|"
    r"dikhao|batao|kya\s+(?:bola|kaha|likha|bheja)|koi|aaya|aya|aayi|aai)"
)
# Words that can sit where a contact name would, but are not names.
_NOT_A_NAME = {
    "whatsapp",
    "message",
    "messages",
    "msg",
    "msgs",
    "text",
    "me",
    "my",
    "him",
    "her",
    "them",
    "it",
    "this",
    "that",
    "a",
    "an",
    "the",
    "any",
    "new",
    "koi",
    "kisi",
    "mujhe",
    "mere",
    "mera",
    "meri",
    "usko",
    "use",
    "unko",
    "sabko",
    "everyone",
    "reply",
    "back",
    "please",
    "personal",
    "business",
    "work",
    "group",
    "abhi",
    "aaj",
    "kal",
    "today",
    "yesterday",
    # verbs and helpers that follow "to"/"ko" but are not people
    "read",
    "say",
    "send",
    "see",
    "do",
    "go",
    "be",
    "write",
    "check",
    "call",
    "karo",
    "kar",
    "karna",
    "dena",
    "bhejo",
    "bhejna",
    "bolo",
    "batao",
    "sunao",
    "padho",
    "kya",
    "number",
    "link",
    # "whatsapp par koi message aaya?": where and whether, not who
    "par",
    "pe",
    "pr",
    "aaya",
    "aya",
    "aayi",
    "aai",
    "aaye",
    "naya",
    "nayi",
    "naye",
    "hai",
}

# A meeting request that also mentions WhatsApp ("schedule a meeting with Rahul and
# whatsapp him the link") is a meeting first; the meeting flow handles it.
_MEETING_REQUEST = re.compile(
    r"\b(?:schedule|book|arrange|set\s*up|fix|plan)\b[^.?!]*\b(?:meeting|meet|call)\b|"
    r"\b(?:meeting|meet)\b[^.?!]*\b(?:schedule|fix|set)\s*kar",
    re.IGNORECASE,
)

# Where the user's own words for the message start.
_CONTENT_MARKER = re.compile(
    r"(?:\b(?:saying|that|to\s+say|ki|ke|kehna\s+hai\s+ki|bolna\s+hai\s+ki)\b|[:\-–—]\s)\s*(.+)$",
    re.IGNORECASE | re.DOTALL,
)
_QUOTED = re.compile(r"[\"“”'‘’](.+?)[\"“”'‘’]")

# Hindi speech recognition writes Devanagari ("साहिल को बोल दो कि मैं लेट हूँ"). The
# command words are read in their Hinglish form, the name before को/से/का/ने is written
# the way a phone saves it ("Sahil"), and the message keeps the user's own script.
_DEVANAGARI = re.compile(r"[\u0900-\u097f]")
_DEVANAGARI_WORD = re.compile(r"[\u0900-\u0963\u0971-\u097f]+")
_HINDI_COMMAND_WORDS = {
    "व्हाट्सएप": "whatsapp", "व्हाट्सऐप": "whatsapp", "वॉट्सऐप": "whatsapp",
    "वॉट्सएप": "whatsapp", "वाट्सएप": "whatsapp", "मैसेज": "message", "मेसेज": "message",
    "मैसेजेस": "messages", "टेक्स्ट": "text", "भेज": "bhej", "भेजो": "bhejo",
    "भेजना": "bhejna", "बोल": "bol", "बोलो": "bolo", "कह": "keh", "कहो": "kaho",
    "बता": "bata", "बताओ": "batao", "लिख": "likh", "लिखो": "likho", "रिप्लाई": "reply",
    "जवाब": "jawab", "कर": "kar", "करो": "karo", "करना": "karna", "दो": "do",
    "देना": "dena", "को": "ko", "से": "se", "का": "ka", "की": "ki", "के": "ke", "ने": "ne",
    "कि": "ki", "पर": "par", "पे": "pe", "उसको": "usko", "उसे": "use", "मुझे": "mujhe",
    "मेरे": "mere", "मेरा": "mera", "मेरी": "meri", "कोई": "koi", "किसी": "kisi",
    "क्या": "kya", "आया": "aaya", "आई": "aayi", "आयी": "aayi", "पढ़ो": "padho",
    "सुनाओ": "sunao", "दिखाओ": "dikhao", "बिज़नेस": "business", "पर्सनल": "personal",
    "प्लीज": "please", "प्लीज़": "please",
}  # fmt: skip
_HINDI_CASE_MARKERS = {"को", "से", "का", "की", "के", "ने"}
# Words that sit before को/से/का but are not people.
_HINDI_NOT_A_NAME = {
    "उस", "इस", "किस", "मुझ", "तुझ", "हम", "तुम", "आप", "सब", "सबको", "दोबारा", "फिर",
    "अभी", "आज", "कल", "घर", "ऑफिस", "उन", "इन", "जिस", "वहां", "यहां", "मैं", "किसी",
    "पहले", "बाद", "शाम", "सुबह", "रात", "टाइम", "समय",
}  # fmt: skip
_HINDI_CONTENT_MARKER = re.compile(
    r"(?:^|\s)(?:कि|कहना\s+है\s+कि|बोलना\s+है\s+कि|लिखना\s+है\s+कि)\s+(.+)$", re.DOTALL
)
_HINDI_TRAILING_COMMAND = re.compile(
    r"[\s,]*(?:(?:(?:पर|पे)\s+)?(?:व्हाट्सएप|व्हाट्सऐप|वॉट्सऐप|वॉट्सएप|वाट्सएप)(?:\s+(?:पर|पे))?"
    r"(?:\s+(?:भेज|बोल|कह)\s*दो)?|(?:भेज|बोल|कह)\s*दो|प्लीज़?)[\s।.!]*$"
)


def _hinglish_view(text: str) -> str:
    """The request with its Devanagari command words and names in Latin letters."""
    words = text.split()
    out = []
    for i, word in enumerate(words):
        core = word.strip("।.,!?\"'“”")
        nxt = words[i + 1].strip("।.,!?") if i + 1 < len(words) else ""
        if not _DEVANAGARI.search(core):
            out.append(word)
        elif core in _HINDI_COMMAND_WORDS:
            out.append(word.replace(core, _HINDI_COMMAND_WORDS[core]))
        elif nxt in _HINDI_CASE_MARKERS and core not in _HINDI_NOT_A_NAME:
            from app.services.command_text import transliterate_name

            out.append(word.replace(core, transliterate_name(core)))
        else:
            out.append(word)
    return " ".join(out)


def _hindi_content(text: str) -> str | None:
    """The user's own Devanagari words after "कि", without the command words after them."""
    match = _HINDI_CONTENT_MARKER.search(text)
    if not match:
        return None
    content = _HINDI_TRAILING_COMMAND.sub("", match.group(1).strip()).strip(" ,")
    return content if len(content) >= 2 else None


@dataclass
class WhatsAppCommand:
    """``kind``: ``check`` (read captured messages), ``send``, or ``needs_detail``."""

    kind: str
    contact: str | None = None
    message: str | None = None
    account_label: str | None = None
    question: str | None = None


def _contact(text: str, strict: bool = False) -> str | None:
    """The person the request is about: "to Rahul", "from Priya", "Rahul ko/ka/ne".

    ``strict`` (used when the word WhatsApp is absent) only trusts Hindi case markers and
    capitalised names, so "a message to read" never yields a contact.
    """
    patterns = [
        (r"\b(?:to|from|for|with)\s+([A-Za-z][\w.]*(?:\s+[A-Z][\w.]*)?)", True),
        (r"\bdid\s+([A-Za-z][\w.]*)\s+(?:say|send|write|text|reply)\b", True),
        (r"\b([A-Za-z][\w.]*)\s+(?:ko|ka|ki|ke|ne|se)\b", False),
        (r"\b(?:reply|message|text|tell|whatsapp)\s+([A-Za-z][\w.]*)\b", True),
    ]
    for pattern, needs_capital in patterns:
        for match in re.finditer(pattern, text, re.IGNORECASE):
            if strict and needs_capital and not match.group(1)[:1].isupper():
                continue
            name = match.group(1).strip()
            words = [w for w in name.split() if w.lower() not in _NOT_A_NAME]
            if not words or re.fullmatch(rf"(?i){_WHATSAPP}|{_MESSAGE}|{_SEND_VERB}", words[0]):
                continue
            # Only keep a second word when it is capitalised ("Rahul Sharma").
            if len(words) > 1 and not words[1][:1].isupper():
                words = words[:1]
            if words[-1].lower() in ("on", "pe", "par", "saying", "that"):
                words = words[:-1]
            if words:
                return " ".join(words)
    return None


def _content(text: str, contact: str | None) -> str | None:
    """The user's own words for the message, or None. Never generated."""
    quoted = _QUOTED.search(text)
    if quoted and len(quoted.group(1).split()) >= 1:
        return quoted.group(1).strip()
    tail = text
    if contact:
        # Look for the marker after the contact name, so "to Rahul that…" works and
        # "ki" inside the command part is not mistaken for the start of the message.
        idx = text.lower().find(contact.lower())
        if idx >= 0:
            tail = text[idx + len(contact) :]
    match = _CONTENT_MARKER.search(tail)
    if not match:
        return None
    content = match.group(1).strip()
    # Drop trailing command words: "... on whatsapp", "... bhej do", "... please".
    content = re.sub(
        rf"(?i)[\s,]*(?:(?:on|pe|par)\s+{_WHATSAPP}|{_WHATSAPP}\s+(?:pe|par|par\s+bhej\s*do)|"
        r"bhej\s*do|bol\s*do|keh\s*do|please|plz)[\s.!]*$",
        "",
        content,
    ).strip(" ,")
    if not content or len(content) < 2:
        return None
    return content[0].upper() + content[1:]


def _account(text: str) -> str | None:
    if re.search(r"\b(?:business|biz|w4b)\b", text, re.IGNORECASE):
        return "business"
    if re.search(r"\bpersonal\b", text, re.IGNORECASE):
        return "personal"
    return None


def parse_whatsapp_command(message: str) -> WhatsAppCommand | None:
    """Return the WhatsApp request in ``message``, or None if it is not one."""
    if not message or not message.strip():
        return None
    text = " ".join(message.strip().split())
    low = text.lower()

    from app.services.device_commands import yields_to_memory_or_reminder

    if yields_to_memory_or_reminder(text) or _MEETING_REQUEST.search(text):
        return None

    original = text
    if _DEVANAGARI.search(text):
        text = _hinglish_view(text)
        low = text.lower()

    says_whatsapp = re.search(_WHATSAPP, low) is not None
    says_message = re.search(rf"\b{_MESSAGE}\b", low) is not None
    if not (says_whatsapp or says_message):
        return None

    contact = _contact(text, strict=not says_whatsapp)
    # Without the word WhatsApp, only treat "message" as WhatsApp when a person is named
    # ("Rahul ka message aaya?"), so "this message is long" stays a normal chat.
    if not says_whatsapp and not contact:
        return None

    account = _account(low)
    wants_send = (
        re.search(rf"\b{_SEND_VERB}\b", low) is not None
        or re.search(rf"(?:{_WHATSAPP}|{_MESSAGE})\s+kar(?:o|\s*do|na|\s*dena)\b", low) is not None
        # "message Rahul", "text him" — as verbs only when a person follows directly.
        or any(
            m.group(1) in ("him", "her", "them") or m.group(1) not in _NOT_A_NAME
            for m in re.finditer(
                r"(?:^|\b(?:please|can\s+you|could\s+you|pls)\s+)(?:message|text|whatsapp)\s+"
                r"([a-z]\w*)",
                low,
            )
        )
        # "whatsapp Amit 'running late'" — a named person plus the user's own words.
        or (contact is not None and _QUOTED.search(text) is not None)
    )
    wants_read = re.search(rf"\b{_READ_VERB}\b", low) is not None or low.endswith("?")
    reads_from = re.search(r"\b(?:from|ka|ki|ke|ne)\b", low) is not None

    # "what did Rahul say", "Rahul ka message aaya?" -> read; "reply to Rahul ..." -> send.
    if wants_send and not (wants_read and reads_from and not _CONTENT_MARKER.search(text)):
        if not contact:
            return WhatsAppCommand(
                kind="needs_detail",
                account_label=account,
                question="The user wants to send a WhatsApp message but did not say to whom. "
                "Ask who it should go to.",
            )
        content = (_hindi_content(original) if original != text else None) or _content(
            text, contact
        )
        if not content:
            return WhatsAppCommand(
                kind="needs_detail",
                contact=contact,
                account_label=account,
                question=f"The user wants to message {contact} on WhatsApp but did not say "
                "what to say. Ask what the message should say. Do not suggest or write one "
                "yourself.",
            )
        return WhatsAppCommand(kind="send", contact=contact, message=content, account_label=account)

    if wants_read or says_whatsapp:
        return WhatsAppCommand(kind="check", contact=contact, account_label=account)
    return None


# --- context & action ------------------------------------------------------------------

_VISIBILITY_NOTE = (
    "Raghvi only sees WhatsApp messages that arrived as notifications on this phone while "
    "notification access was on — not full chat history, not messages read on another "
    "device, and not the user's own sent messages."
)


async def resolve_whatsapp_command(
    command: WhatsAppCommand, user_id: str, session: AsyncSession
) -> tuple[str, dict[str, Any] | None]:
    """Build the reply's ground truth and, for a send, the action the user confirms."""
    from app.services.communication_service import CommunicationService

    if command.kind == "needs_detail":
        return (
            f"[WHATSAPP: NEEDS DETAIL]\n{command.question}\nNothing has been drafted or sent.",
            None,
        )

    if command.kind == "check":
        from app.services.account_status import whatsapp_reading_context

        # Without notification access there is nothing to read: say so, don't guess.
        blocked = await whatsapp_reading_context(user_id, session)
        if blocked:
            return blocked, None
        msgs = await CommunicationService.get_whatsapp_messages(
            user_id=user_id,
            sender_name=command.contact,
            account_label_query=command.account_label,
            limit=6,
            session=session,
        )
        who = command.contact or "anyone"
        if not msgs:
            return (
                f"[WHATSAPP: NO CAPTURED MESSAGES FROM {who.upper()}]\n"
                f"{_VISIBILITY_NOTE}\n"
                "Say you haven't seen any; do not guess or invent messages.",
                None,
            )
        lines = [
            f"- {m.received_at:%d %b %H:%M} UTC · {m.thread_id or m.sender_name}"
            + (f" · {m.sender_name}" if m.thread_id and m.thread_id != m.sender_name else "")
            + f": '{m.body}'"
            for m in msgs
        ]
        scope = f"from {command.contact}" if command.contact else "latest"
        return (
            f"[WHATSAPP: CAPTURED MESSAGES ({scope})]\n"
            + "\n".join(lines)
            + f"\n{_VISIBILITY_NOTE}\n"
            "Summarise only these; never add messages that are not listed.",
            None,
        )

    # send
    recent = await CommunicationService.get_whatsapp_messages(
        user_id=user_id,
        sender_name=command.contact,
        account_label_query=command.account_label,
        limit=1,
        session=session,
    )
    conversation = (recent[0].thread_id or recent[0].sender_name) if recent else None
    contact = recent[0].sender_name if recent and not recent[0].thread_id else command.contact
    params: dict[str, Any] = {"contact": contact, "message": command.message}
    if conversation:
        params["conversation"] = conversation
    if command.account_label:
        params["account"] = command.account_label
    action = {
        "action_type": "send_whatsapp_message",
        "parameters": params,
        "description": f"WhatsApp to {contact}",
        "status": "needs_confirmation",
    }
    context = (
        "[WHATSAPP: DRAFT READY — NOT SENT]\n"
        f"To: {contact}\nMessage (the user's own words): '{command.message}'\n"
        "The user must tap Send in the app. Repeat the message back and ask them to confirm. "
        "Never say it was sent, and do not change or add to the message."
    )
    from app.core.device_access import device_allows

    if device_allows("whatsapp_notifications") is False:
        # Sending still works: the app opens WhatsApp with the text filled in.
        context += (
            "\nWhatsApp notification access is off, so the app will open WhatsApp with this "
            "message filled in and they tap Send there. If they'd like you to reply "
            "directly in future, they can turn on Settings → Permissions → WhatsApp "
            "notification access. Mention this lightly, once."
        )
    return context, action
