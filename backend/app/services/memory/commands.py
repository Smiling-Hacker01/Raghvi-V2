"""Explicit "remember ..." / "forget ..." requests, handled before Raghvi replies.

Raghvi must never say she remembered (or forgot) something unless it really happened.
So an explicit request is saved or deleted and committed first, and the outcome is
handed to the model as a status note it has to follow.
"""

import logging
import re
from dataclasses import dataclass, field
from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.memory import Memory
from app.services.memory.service import MemoryService

logger = logging.getLogger(__name__)

# Optional greeting, name and politeness before the request itself.
_LEAD = (
    r"^\s*(?:(?:hey|hi|ok|okay|acha|accha)[\s,]+)?(?:raghvi|raghavi)?[\s,:-]*"
    r"(?:please|pls|zara)?\s*"
)
_YAAD = r"yaad\s+rakh(?:na|o|iye|iyega|ega)?"

_REMEMBER_PATTERNS = (
    re.compile(
        _LEAD + r"(?:remember|don'?t\s+forget|do\s+not\s+forget|note\s+down|make\s+a\s+note|"
        r"keep\s+in\s+mind)\s+(?:that\s+)?(?P<content>.+)$",
        re.IGNORECASE | re.DOTALL,
    ),
    re.compile(_LEAD + _YAAD + r"\s+(?:ki\s+)?(?P<content>.+)$", re.IGNORECASE | re.DOTALL),
    re.compile(
        _LEAD + r"(?P<content>.+?)\s*[,.]\s*remember\s+(?:that|this)[\s.!]*$",
        re.IGNORECASE | re.DOTALL,
    ),
    # Spoken Hinglish has no punctuation: "meri meetings 4 baje ke baad yaad rakhna".
    re.compile(
        _LEAD + r"(?P<content>.+?)[\s,.-]+" + _YAAD + r"[\s.!]*$", re.IGNORECASE | re.DOTALL
    ),
)

_FORGET_PATTERNS = (
    re.compile(
        _LEAD + r"forget\s+(?:that\s+|about\s+)?(?P<content>.+)$", re.IGNORECASE | re.DOTALL
    ),
    re.compile(
        _LEAD + r"(?:delete|remove|erase)\s+(?:the\s+|my\s+)?memor(?:y|ies)\s+"
        r"(?:that\s+|about\s+|of\s+)?(?P<content>.+)$",
        re.IGNORECASE | re.DOTALL,
    ),
    re.compile(_LEAD + r"bhool\s+jao\s+(?:ki\s+)?(?P<content>.+)$", re.IGNORECASE | re.DOTALL),
    re.compile(_LEAD + r"(?P<content>.+?)[\s,.-]+bhool\s+jao[\s.!]*$", re.IGNORECASE | re.DOTALL),
)

# "Remember to call mom" is a reminder, handled by task extraction, not a memory.
_NOT_A_MEMORY = re.compile(r"^(?:to|when|me|him|her|them)\b", re.IGNORECASE)
# A request ending on a pronoun ("tum mujhe yaad rakhna") asks to be remembered, it
# states no fact.
_ENDS_ON_PRONOUN = re.compile(
    r"\b(?:mujhe|hume|humein|usko|unko|use|unhe|isko|tum|aap|me|us|him|her|them)$",
    re.IGNORECASE,
)
_VAGUE = {"it", "this", "that", "everything", "all", "all of it", "sab", "sab kuch"}

_FIRST_PERSON_START = re.compile(r"^(?:I|I'm|I've|I'll|I'd|my|My)\b")
_FIRST_PERSON = (
    (re.compile(r"\bI am\b"), "you are"),
    (re.compile(r"\bI'm\b"), "you're"),
    (re.compile(r"\bI was\b"), "you were"),
    (re.compile(r"\bI've\b"), "you've"),
    (re.compile(r"\bI'll\b"), "you'll"),
    (re.compile(r"\bI'd\b"), "you'd"),
    (re.compile(r"\bI\b"), "you"),
    (re.compile(r"\bmyself\b", re.IGNORECASE), "yourself"),
    (re.compile(r"\bmine\b", re.IGNORECASE), "yours"),
    (re.compile(r"\bmy\b", re.IGNORECASE), "your"),
    (re.compile(r"\bme\b", re.IGNORECASE), "you"),
)

_STOPWORDS = {
    "a", "about", "am", "an", "and", "are", "hai", "i", "in", "is", "ka", "ke", "ki", "ko",
    "me", "memory", "my", "of", "on", "the", "to", "was", "you", "your",
}  # fmt: skip

Action = Literal["remember", "forget"]
Outcome = Literal[
    "saved",
    "pending_approval",
    "already_saved",
    "not_saved",
    "forgotten",
    "not_found",
    "ambiguous",
    "not_forgotten",
    "needs_detail",
]


@dataclass(frozen=True)
class MemoryCommand:
    action: Action
    content: str


@dataclass
class MemoryCommandResult:
    action: Action
    outcome: Outcome
    content: str
    matches: list[str] = field(default_factory=list)
    reason: str | None = None

    def prompt_context(self) -> str:
        """Status note for the system prompt. The model must report exactly this."""
        quoted = f'"{self.content}"'
        notes: dict[str, str] = {
            "saved": f"Saved permanently: {quoted}. You can tell the user you will remember it.",
            "pending_approval": (
                f"{quoted} looked personal or sensitive, so it is stored but held until the "
                "user approves it in the Memories screen. Tell them that; do not say it is "
                "remembered yet."
            ),
            "already_saved": f"This was already saved: {quoted}. Tell the user you already knew.",
            "not_saved": (
                f"Saving {quoted} FAILED ({self.reason or 'unknown error'}). Tell the user "
                "honestly that it was not saved and ask them to try again."
            ),
            "forgotten": (
                f"Deleted: {quoted}. Confirm it is forgotten and do not bring it up again."
            ),
            "not_found": (
                f"No saved memory matched {quoted}. Nothing was deleted. Tell the user so."
            ),
            "not_forgotten": (
                f"Deleting {quoted} FAILED ({self.reason or 'unknown error'}); it is still "
                "saved. Tell the user honestly and ask them to try again."
            ),
            "ambiguous": (
                "Several saved memories match, so nothing was deleted:\n"
                + "\n".join(f"- {m}" for m in self.matches)
                + "\nAsk the user which one to forget."
            ),
            "needs_detail": (
                "The user asked you to remember something but didn't say what. Ask them."
                if self.action == "remember"
                else "The user asked you to forget something but didn't say exactly what. "
                "Nothing was deleted. Ask what to forget; to delete everything, point them "
                "to the Memories screen."
            ),
        }
        return (
            f"[MEMORY STATUS: {self.outcome.upper()}]\n{notes[self.outcome]}\n"
            "Do not claim anything about saving or forgetting beyond this note."
        )


def _clean(content: str) -> str:
    return content.strip().strip("\"'").rstrip(".!").strip()


def parse_memory_command(message: str) -> MemoryCommand | None:
    """Recognise an explicit request to remember or forget something."""
    text = (message or "").strip()
    if not text or text.endswith("?"):
        return None  # "Do you remember ...?" asks, it doesn't instruct.

    for action, patterns in (("forget", _FORGET_PATTERNS), ("remember", _REMEMBER_PATTERNS)):
        for pattern in patterns:
            match = pattern.match(text)
            if not match:
                continue
            content = _clean(match.group("content"))
            if _NOT_A_MEMORY.match(content) or (
                action == "remember" and _ENDS_ON_PRONOUN.search(content)
            ):
                return None
            return MemoryCommand(action=action, content=content)
    return None


def to_second_person(content: str) -> str:
    """'I prefer meetings after 4 PM' -> 'You prefer meetings after 4 PM'.

    Raghvi reads memories under "Things I know about you". English verbs don't change
    between I and you (am/was aside), so this is safe; Hinglish is left untouched.
    """
    if not _FIRST_PERSON_START.match(content):
        return content
    converted = content
    for pattern, replacement in _FIRST_PERSON:
        converted = pattern.sub(replacement, converted)
    return converted[:1].upper() + converted[1:]


def _tokens(text: str) -> set[str]:
    return {w for w in re.findall(r"[\w']+", text.lower()) if w not in _STOPWORDS and len(w) > 1}


async def _all_memories(user_id: str, session: AsyncSession) -> list[Memory]:
    approved = await MemoryService.get_approved_memories(
        user_id=user_id, limit=1000, session=session
    )
    pending = await MemoryService.get_pending_memories(user_id=user_id, session=session)
    return approved + pending


async def _remember(user_id: str, content: str, session: AsyncSession) -> MemoryCommandResult:
    fact = to_second_person(content)
    if content.lower() in _VAGUE or len(content.split()) < 3 or not _tokens(fact):
        return MemoryCommandResult("remember", "needs_detail", content)

    fact_tokens = _tokens(fact)
    for memory in await _all_memories(user_id, session):
        existing = MemoryService.readable_content(memory)
        if existing and _tokens(existing) == fact_tokens:
            outcome = "already_saved" if memory.is_approved else "pending_approval"
            return MemoryCommandResult("remember", outcome, existing)

    try:
        _, approved, _ = await MemoryService.create_memory(
            user_id=user_id, content=fact, session=session
        )
        await session.commit()
    except ValueError as e:
        await session.rollback()
        return MemoryCommandResult("remember", "not_saved", fact, reason=str(e))
    except Exception:
        logger.exception(f"Saving an explicit memory failed for user {user_id}")
        await session.rollback()
        return MemoryCommandResult("remember", "not_saved", fact, reason="a storage error")

    return MemoryCommandResult("remember", "saved" if approved else "pending_approval", fact)


async def _forget(user_id: str, content: str, session: AsyncSession) -> MemoryCommandResult:
    query = _tokens(to_second_person(content))
    if content.lower() in _VAGUE or not query:
        return MemoryCommandResult("forget", "needs_detail", content)

    matches = [
        (memory, text)
        for memory in await _all_memories(user_id, session)
        if (text := MemoryService.readable_content(memory)) and query <= _tokens(text)
    ]
    if not matches:
        return MemoryCommandResult("forget", "not_found", content)
    if len(matches) > 1:
        return MemoryCommandResult(
            "forget", "ambiguous", content, matches=[text for _, text in matches]
        )

    memory, text = matches[0]
    try:
        if memory.is_approved:
            await MemoryService.delete_memory(user_id, str(memory.id), session)
        else:
            await MemoryService.reject_memory(user_id, str(memory.id), session)
    except Exception:
        logger.exception(f"Forgetting memory {memory.id} failed for user {user_id}")
        await session.rollback()
        return MemoryCommandResult("forget", "not_forgotten", text, reason="a storage error")
    return MemoryCommandResult("forget", "forgotten", text)


async def handle_memory_command(
    user_id: str, message: str, session: AsyncSession, command: MemoryCommand | None = None
) -> MemoryCommandResult | None:
    """Carry out an explicit remember/forget request, committed before Raghvi replies.

    ``command`` is the request already understood from the message; without it the
    message is parsed here. Returns None when the message isn't such a request.
    """
    if command is None:
        command = parse_memory_command(message)
    if command is None:
        return None
    if command.action == "remember":
        result = await _remember(str(user_id), command.content, session)
    else:
        result = await _forget(str(user_id), command.content, session)
    logger.info(f"Memory command for user {user_id}: {command.action} -> {result.outcome}")
    return result
