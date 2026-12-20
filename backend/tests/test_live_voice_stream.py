"""Integration tests for POST /chat/live-gemini-voice/stream (SSE streaming voice).

Locks in that Raghvi speaks as the reply loads:
- the endpoint is authenticated;
- it emits a single `audio` event for the whole reply (smooth, one-shot synthesis);
- chat_text is returned for display in the final `done` event and is never spoken;
- the turn is persisted to the user's conversation history.
"""

import json

import pytest
from httpx import AsyncClient

import app.services.ai.providers.gemini as gemini_module
import app.services.voice.voice_adapter_builder as voice_builder
from app.services.subscription_service import SubscriptionService

pytestmark = pytest.mark.asyncio


class _StubVoiceResponse:
    audio_data = b"FAKE_AUDIO"
    audio_format = "wav"


class _StubVoiceAdapter:
    async def synthesize_speech(self, request):
        return _StubVoiceResponse()


class _StreamGeminiAdapter:
    """Yields a tagged persona reply in fragments, like a real token stream."""

    def __init__(self, *args, **kwargs):
        pass

    async def send_message_stream(self, messages, system_prompt, max_tokens=2000, temperature=0.7):
        for part in [
            "<emotion>happy</emotion><voice_text>",
            "नमस्ते! ",
            "मैं राघवी हूँ। ",
            "कैसे हो?",
            "</voice_text><chat_text>Hi! I'm Raghvi.</chat_text>",
        ]:
            yield part


def _premium_stub(value: bool):
    async def _stub(*args, **kwargs):
        return value

    return _stub


@pytest.fixture(autouse=True)
def _stub_providers(monkeypatch):
    monkeypatch.setattr(gemini_module, "GeminiAdapter", _StreamGeminiAdapter)
    monkeypatch.setattr(
        voice_builder, "build_tiered_voice_adapter", lambda is_premium: _StubVoiceAdapter()
    )
    monkeypatch.setattr(SubscriptionService, "has_premium_access", _premium_stub(True))
    yield


def _parse_sse(body: str) -> list[tuple[str, dict]]:
    events = []
    for block in body.strip().split("\n\n"):
        if not block.strip():
            continue
        event_name = None
        data = None
        for line in block.splitlines():
            if line.startswith("event:"):
                event_name = line[len("event:") :].strip()
            elif line.startswith("data:"):
                data = json.loads(line[len("data:") :].strip())
        if event_name:
            events.append((event_name, data))
    return events


async def test_stream_requires_authentication(client: AsyncClient):
    resp = await client.post("/chat/live-gemini-voice/stream", json={"message": "hi"})
    assert resp.status_code == 401


async def test_stream_emits_single_audio_then_done(client: AsyncClient, auth_headers: dict):
    resp = await client.post(
        "/chat/live-gemini-voice/stream",
        json={"message": "who are you?"},
        headers=auth_headers,
    )
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")

    events = _parse_sse(resp.text)
    kinds = [e[0] for e in events]
    assert kinds[0] == "meta"
    assert kinds[-1] == "done"

    audio_events = [d for (k, d) in events if k == "audio"]
    # a single audio event for the whole reply (one-shot synthesis → smooth flow)
    assert len(audio_events) == 1
    audio = audio_events[0]
    assert audio["seq"] == 0
    assert audio["text"] == "नमस्ते! मैं राघवी हूँ। कैसे हो?"
    assert audio["audio_base64"]
    # chat_text must never be spoken
    assert "Raghvi" not in audio["text"]

    done = events[-1][1]
    assert done["assistant_message"] == "Hi! I'm Raghvi."
    assert done["provider"] == "Raghvi Voice (Premium)"


async def test_stream_persists_turn_to_history(client: AsyncClient, auth_headers: dict):
    await client.post(
        "/chat/live-gemini-voice/stream",
        json={"message": "remember I like filter coffee"},
        headers=auth_headers,
    )
    history = await client.get("/chat/history", headers=auth_headers)
    assert history.status_code == 200
    roles = [(m["role"], m["content"]) for m in history.json()["messages"]]
    assert ("user", "remember I like filter coffee") in roles
    assert ("assistant", "Hi! I'm Raghvi.") in roles


async def test_stream_empty_message_rejected(client: AsyncClient, auth_headers: dict):
    resp = await client.post(
        "/chat/live-gemini-voice/stream", json={"message": "   "}, headers=auth_headers
    )
    assert resp.status_code == 422


class _CutOffGeminiAdapter(_StreamGeminiAdapter):
    """A reply that stops before its closing tags, as a token limit or dropped stream does."""

    async def send_message_stream(self, messages, system_prompt, max_tokens=2000, temperature=0.7):
        for part in ["<emotion>playful</emotion>\n<voice_text>", "Arre suno toh... kal milte"]:
            yield part


async def test_cut_off_reply_never_shows_raw_tags(
    client: AsyncClient, auth_headers: dict, monkeypatch
):
    monkeypatch.setattr(gemini_module, "GeminiAdapter", _CutOffGeminiAdapter)
    resp = await client.post(
        "/chat/live-gemini-voice/stream", json={"message": "hello"}, headers=auth_headers
    )
    events = dict(_parse_sse(resp.text))
    assert events["done"]["assistant_message"] == "Arre suno toh... kal milte"
    assert "<" not in events["audio"]["text"]


async def test_hindi_alarm_request_reaches_the_phone(client: AsyncClient, auth_headers: dict):
    resp = await client.post(
        "/chat/live-gemini-voice/stream",
        json={"message": "कल सुबह 6 बजे का अलार्म लगा दो"},
        headers=auth_headers,
    )
    proposal = dict(_parse_sse(resp.text))["done"]["action_proposal"]
    assert proposal["action_type"] == "set_alarm"
    assert proposal["parameters"] == {"hour": 6, "minute": 0}
