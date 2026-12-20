"""Split a persona reply into what Raghvi says aloud and what the chat shows.

The persona answers in ``<emotion>…</emotion><voice_text>…</voice_text><chat_text>…</chat_text>``.
A reply cut short (token limit, dropped stream) or a model that forgets a closing tag
must still never show raw tags to the user, so every part is read up to its closing tag
or the next tag, whichever comes first, and any leftover tag is removed.
"""

import re
from dataclasses import dataclass

_FLAGS = re.DOTALL | re.IGNORECASE
_TAG_NAMES = r"(?:emotion|voice_text|chat_text|thought|thinking)"
_NEXT = rf"(?=</?{_TAG_NAMES}\b[^>]*>|$)"
_EMOTION = re.compile(rf"<emotion\b[^>]*>(.*?){_NEXT}", _FLAGS)
_VOICE = re.compile(rf"<voice_text\b[^>]*>(.*?){_NEXT}", _FLAGS)
_CHAT = re.compile(rf"<chat_text\b[^>]*>(.*?){_NEXT}", _FLAGS)
_THOUGHT = re.compile(r"<(thought|thinking)\b[^>]*>.*?(?:</\1>|$)", _FLAGS)
_ANY_TAG = re.compile(rf"</?{_TAG_NAMES}\b[^>]*>", _FLAGS)


@dataclass
class PersonaReply:
    spoken: str
    display: str
    emotion: str | None


def strip_tags(text: str) -> str:
    """Text with every persona tag (and any hidden reasoning) removed."""
    text = _THOUGHT.sub(" ", text)
    text = _EMOTION.sub(" ", text)
    text = _ANY_TAG.sub(" ", text)
    return re.sub(r"[ \t]+", " ", text).strip()


def split_persona_reply(raw: str) -> PersonaReply:
    """The spoken part, the displayed part and the emotion of a persona reply.

    Missing parts fall back to each other, then to the whole reply without its tags.
    """
    raw = raw or ""
    emotion_m = _EMOTION.search(raw)
    voice_m = _VOICE.search(raw)
    chat_m = _CHAT.search(raw)
    voice = strip_tags(voice_m.group(1)) if voice_m else ""
    chat = strip_tags(chat_m.group(1)) if chat_m else ""
    whole = strip_tags(raw)
    spoken = voice or chat or whole
    display = chat or voice or whole
    emotion = strip_tags(emotion_m.group(1)).lower() if emotion_m else None
    return PersonaReply(spoken=spoken, display=display, emotion=emotion or None)
