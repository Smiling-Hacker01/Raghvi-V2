"""Explicit remember/forget requests are carried out before Raghvi replies, honestly."""

from typing import Any
from unittest.mock import patch

import pytest
from httpx import AsyncClient

import app.services.ai.providers.gemini as gemini_module
import app.services.voice.voice_adapter_builder as voice_builder
from app.services.background_jobs import JobQueue
from app.services.chat import ChatService
from app.services.memory.commands import (
    MemoryCommand,
    handle_memory_command,
    parse_memory_command,
    to_second_person,
)
from app.services.memory.service import MemoryService

# ---------------------------------------------------------------------------
# Recognising requests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        (
            "Raghvi, remember that I prefer meetings after 4 PM.",
            MemoryCommand("remember", "I prefer meetings after 4 PM"),
        ),
        (
            "please remember my sister's name is Asha",
            MemoryCommand("remember", "my sister's name is Asha"),
        ),
        (
            "don't forget that Rahul's birthday is 5 March",
            MemoryCommand("remember", "Rahul's birthday is 5 March"),
        ),
        (
            "I'm allergic to peanuts. Remember that.",
            MemoryCommand("remember", "I'm allergic to peanuts"),
        ),
        (
            "meri meetings 4 baje ke baad hoti hain yaad rakhna",
            MemoryCommand("remember", "meri meetings 4 baje ke baad hoti hain"),
        ),
        (
            "yaad rakhna ki main vegetarian hoon",
            MemoryCommand("remember", "main vegetarian hoon"),
        ),
        ("forget that I like tea", MemoryCommand("forget", "I like tea")),
        ("delete the memory about my old job", MemoryCommand("forget", "my old job")),
        ("Rahul wali baat bhool jao", MemoryCommand("forget", "Rahul wali baat")),
        ("forget it", MemoryCommand("forget", "it")),
    ],
)
def test_explicit_requests_are_recognised(message: str, expected: MemoryCommand) -> None:
    assert parse_memory_command(message) == expected


@pytest.mark.parametrize(
    "message",
    [
        "Do you remember my birthday?",
        "remember to call mom at 5",  # a reminder, handled by task extraction
        "don't forget to buy milk",
        "I will always remember this",
        "tum mujhe yaad rakhna",  # "remember me", not a fact
        "I forget things a lot",
        "what's the weather today",
        "",
    ],
)
def test_ordinary_messages_are_not_commands(message: str) -> None:
    assert parse_memory_command(message) is None


@pytest.mark.parametrize(
    ("said", "stored"),
    [
        ("I prefer meetings after 4 PM", "You prefer meetings after 4 PM"),
        ("My sister's name is Asha", "Your sister's name is Asha"),
        ("I'm allergic to peanuts", "You're allergic to peanuts"),
        ("I told my boss about me", "You told your boss about you"),
        ("Rahul's birthday is 5 March", "Rahul's birthday is 5 March"),
        # Hinglish "me" means "in"; it must never become "you".
        ("meri meetings office me hoti hain", "meri meetings office me hoti hain"),
    ],
)
def test_memories_are_stored_in_second_person(said: str, stored: str) -> None:
    assert to_second_person(said) == stored


# ---------------------------------------------------------------------------
# Remembering
# ---------------------------------------------------------------------------


async def _approved(test_session, user_or_id) -> list[str]:
    user_id = user_or_id if isinstance(user_or_id, str) else str(user_or_id.id)
    memories = await MemoryService.get_approved_memories(
        user_id=user_id, limit=100, session=test_session
    )
    return [MemoryService.readable_content(m) for m in memories]


async def test_remember_is_committed_before_reply(test_session, user) -> None:
    result = await handle_memory_command(
        str(user.id), "Raghvi, remember that I prefer meetings after 4 PM", test_session
    )
    assert result.outcome == "saved"
    assert result.content == "You prefer meetings after 4 PM"

    # A rollback can't undo it: it was committed, not just flushed.
    await test_session.rollback()
    assert "You prefer meetings after 4 PM" in await _approved(test_session, user)
    assert "[MEMORY STATUS: SAVED]" in result.prompt_context()


async def test_remembering_twice_does_not_duplicate(test_session, user) -> None:
    await handle_memory_command(str(user.id), "remember that I like masala chai", test_session)
    again = await handle_memory_command(
        str(user.id), "please remember I like masala chai.", test_session
    )
    assert again.outcome == "already_saved"
    assert (await _approved(test_session, user)).count("You like masala chai") == 1


async def test_sensitive_memory_is_reported_as_awaiting_approval(test_session, user) -> None:
    # The rules engine flags "password:"; "my password is X" is not caught (known gap).
    result = await handle_memory_command(
        str(user.id), "remember that my wifi password: Hunter2Secret", test_session
    )
    assert result.outcome == "pending_approval"
    assert "do not say it is remembered yet" in result.prompt_context()
    assert not any("password" in m for m in await _approved(test_session, user))


async def test_failed_save_is_reported_as_not_saved(test_session, user) -> None:
    async def _broken(*args: Any, **kwargs: Any):
        raise RuntimeError("database is down")

    user_id = str(user.id)  # the handler's rollback expires the fixture object
    with patch.object(MemoryService, "create_memory", _broken):
        result = await handle_memory_command(
            user_id, "remember that I prefer window seats", test_session
        )
    assert result.outcome == "not_saved"
    assert "FAILED" in result.prompt_context()
    assert "database is down" not in result.prompt_context()
    assert await _approved(test_session, user_id) == []


async def test_too_vague_to_remember_asks_instead(test_session, user) -> None:
    result = await handle_memory_command(str(user.id), "remember my birthday", test_session)
    assert result.outcome == "needs_detail"
    assert await _approved(test_session, user) == []


# ---------------------------------------------------------------------------
# Forgetting
# ---------------------------------------------------------------------------


async def test_forget_deletes_exactly_the_matching_memory(test_session, user) -> None:
    await handle_memory_command(str(user.id), "remember that I like green tea", test_session)
    await handle_memory_command(str(user.id), "remember that I like black coffee", test_session)

    result = await handle_memory_command(str(user.id), "forget that I like green tea", test_session)

    assert result.outcome == "forgotten"
    assert result.content == "You like green tea"
    assert await _approved(test_session, user) == ["You like black coffee"]


async def test_ambiguous_forget_deletes_nothing(test_session, user) -> None:
    await handle_memory_command(str(user.id), "remember that I like green tea", test_session)
    await handle_memory_command(str(user.id), "remember that I like black coffee", test_session)

    result = await handle_memory_command(str(user.id), "forget that I like", test_session)

    assert result.outcome == "ambiguous"
    assert sorted(result.matches) == ["You like black coffee", "You like green tea"]
    assert len(await _approved(test_session, user)) == 2


async def test_forgetting_something_unknown_says_so(test_session, user) -> None:
    result = await handle_memory_command(str(user.id), "forget about my old job", test_session)
    assert result.outcome == "not_found"
    assert "Nothing was deleted" in result.prompt_context()


async def test_forget_it_asks_what_to_forget(test_session, user) -> None:
    await handle_memory_command(str(user.id), "remember that I like green tea", test_session)
    result = await handle_memory_command(str(user.id), "forget it", test_session)
    assert result.outcome == "needs_detail"
    assert len(await _approved(test_session, user)) == 1


# ---------------------------------------------------------------------------
# Through the chat pipelines
# ---------------------------------------------------------------------------


class _RecordingAI:
    last_system_prompt: str | None = None

    async def send_message(self, messages, system_prompt, **kwargs):
        _RecordingAI.last_system_prompt = system_prompt
        return (
            "<emotion>happy</emotion><voice_text>Theek hai.</voice_text>"
            "<chat_text>Got it.</chat_text>",
            5,
            "stub",
        )


async def test_text_chat_reply_is_told_the_memory_was_saved(test_session, user) -> None:
    with patch("app.services.chat.get_ai_client", lambda: _RecordingAI()):
        await ChatService.send_message(
            user_id=user.id,
            user_message_content="remember that I prefer meetings after 4 PM",
            session=test_session,
            skip_background_extraction=True,
        )

    prompt = _RecordingAI.last_system_prompt or ""
    assert "[MEMORY STATUS: SAVED]" in prompt
    assert "MEMORY HONESTY" in prompt
    assert "You prefer meetings after 4 PM" in await _approved(test_session, user)


class _StubGemini:
    last_system_prompt: str | None = None

    def __init__(self, *args, **kwargs):
        pass

    async def send_message(self, messages, system_prompt, max_tokens=2000, temperature=0.7):
        _StubGemini.last_system_prompt = system_prompt
        return "<voice_text>ठीक है</voice_text><chat_text>Okay.</chat_text>", 3


class _StubVoice:
    async def synthesize_speech(self, request):
        class _Audio:
            audio_data = b"AUDIO"
            audio_format = "wav"

        return _Audio()


@pytest.fixture
def live_stubs(monkeypatch):
    monkeypatch.setattr(gemini_module, "GeminiAdapter", _StubGemini)
    monkeypatch.setattr(
        voice_builder, "build_tiered_voice_adapter", lambda is_premium: _StubVoice()
    )
    enqueued: list[str] = []
    real_enqueue = JobQueue.enqueue

    async def _recording_enqueue(session, job_type, payload, max_attempts=3):
        if job_type == "extract_turn":
            # One job per message; what it will look for is in its flags.
            enqueued.append(f"extract_turn facts={payload['facts']} tasks={payload['tasks']}")
        else:
            enqueued.append(job_type)
        return await real_enqueue(session, job_type, payload, max_attempts)

    monkeypatch.setattr(JobQueue, "enqueue", staticmethod(_recording_enqueue))
    return enqueued


async def test_live_voice_saves_explicit_memory(
    client: AsyncClient, auth_headers: dict, live_stubs: list[str]
) -> None:
    resp = await client.post(
        "/chat/live-gemini-voice",
        json={"message": "Raghvi, remember that I prefer meetings after 4 PM"},
        headers=auth_headers,
    )
    assert resp.status_code == 200, resp.text
    assert "[MEMORY STATUS: SAVED]" in (_StubGemini.last_system_prompt or "")

    memories = (await client.get("/memories", headers=auth_headers)).json()["memories"]
    assert [m["content"] for m in memories] == ["You prefer meetings after 4 PM"]
    # Already handled: it must not be extracted again in other words.
    assert live_stubs == ["extract_turn facts=False tasks=True"]


async def test_live_voice_now_queues_memory_extraction(
    client: AsyncClient, auth_headers: dict, live_stubs: list[str]
) -> None:
    # Live voice is the app's default mode and used to save nothing the user said.
    resp = await client.post(
        "/chat/live-gemini-voice",
        json={"message": "I just moved to Pune for a new job"},
        headers=auth_headers,
    )
    assert resp.status_code == 200, resp.text
    assert live_stubs == ["extract_turn facts=True tasks=True"]
    assert "[MEMORY STATUS:" not in (_StubGemini.last_system_prompt or "")
