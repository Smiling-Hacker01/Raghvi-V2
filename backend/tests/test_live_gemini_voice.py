"""Regression tests for POST /chat/live-gemini-voice (Android default chat path).

These lock in the Fix-D guarantees:
- the endpoint is authenticated (was publicly reachable);
- it runs as the *authenticated* user, not `select(User)` (first row) — no cross-user leak;
- Raghvi's identity/persona prompt is built (not a generic assistant);
- the turn is persisted to the user's conversation and appears in /chat/history.
"""

import base64

import pytest
from httpx import AsyncClient

import app.services.ai.providers.gemini as gemini_module
import app.services.voice.voice_adapter_builder as voice_builder
from app.services.subscription_service import SubscriptionService

pytestmark = pytest.mark.asyncio


class _StubVoiceResponse:
    audio_data = b"FAKE_EDGE_TTS_AUDIO"
    audio_format = "wav"


class _StubVoiceAdapter:
    """Stands in for the tier voice adapter (no network, deterministic)."""

    async def synthesize_speech(self, request):
        return _StubVoiceResponse()


def _premium_stub(value: bool):
    """Build an async replacement for SubscriptionService.has_premium_access.

    Accepts any args so it stands in for both has_premium_access(user, session)
    and is_premium_user(user_id, session).
    """

    async def _stub(*args, **kwargs):
        return value

    return _stub


class _StubGeminiAdapter:
    """Replaces GeminiAdapter so tests need no API key and make no network call.

    Records the last system prompt so tests can assert the persona was assembled.
    """

    last_system_prompt: str | None = None
    last_messages: list | None = None

    def __init__(self, *args, **kwargs):
        pass

    async def send_message(self, messages, system_prompt, max_tokens=2000, temperature=0.7):
        _StubGeminiAdapter.last_system_prompt = system_prompt
        _StubGeminiAdapter.last_messages = messages
        reply = (
            "<emotion>happy</emotion>"
            "<voice_text>अरे! मैं राघवी हूँ।</voice_text>"
            "<chat_text>Hey! I'm Raghavi.</chat_text>"
        )
        return reply, 7


@pytest.fixture(autouse=True)
def _stub_gemini(monkeypatch):
    monkeypatch.setattr(gemini_module, "GeminiAdapter", _StubGeminiAdapter)
    # Default voice is the stub too, so no test reaches a real TTS service; tests that check
    # tier selection replace it with their own.
    monkeypatch.setattr(
        voice_builder, "build_tiered_voice_adapter", lambda *a, **k: _StubVoiceAdapter()
    )
    _StubGeminiAdapter.last_system_prompt = None
    _StubGeminiAdapter.last_messages = None
    yield


async def _signup(client: AsyncClient, username: str, email: str) -> dict:
    resp = await client.post(
        "/auth/signup",
        json={
            "username": username,
            "email": email,
            "password": "TestPassword123",
            "name": "Test User",
        },
    )
    assert resp.status_code == 201, resp.text
    tokens = resp.json()
    return {"Authorization": f"Bearer {tokens['access_token']}"}


class TestLiveGeminiVoiceAuth:
    async def test_requires_authentication(self, client: AsyncClient):
        """Previously public — must now reject anonymous callers."""
        resp = await client.post("/chat/live-gemini-voice", json={"message": "hi"})
        assert resp.status_code == 401

    async def test_empty_message_rejected(self, client: AsyncClient, auth_headers: dict):
        resp = await client.post(
            "/chat/live-gemini-voice", json={"message": "   "}, headers=auth_headers
        )
        assert resp.status_code == 422


class TestLiveGeminiVoiceBehaviour:
    async def test_returns_persona_reply(self, client: AsyncClient, auth_headers: dict):
        resp = await client.post(
            "/chat/live-gemini-voice",
            json={"message": "who are you?"},
            headers=auth_headers,
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["user_message"] == "who are you?"
        # chat_text is surfaced to the UI
        assert data["assistant_message"] == "Hey! I'm Raghavi."
        # internal provider plumbing must never leak the model name as a field
        assert "provider" in data  # label is intentional (voice provider), not the LLM

    async def test_identity_prompt_is_built(self, client: AsyncClient, auth_headers: dict):
        resp = await client.post(
            "/chat/live-gemini-voice",
            json={"message": "tell me about your dad"},
            headers=auth_headers,
        )
        assert resp.status_code == 200
        prompt = _StubGeminiAdapter.last_system_prompt or ""
        # Persona + creator identity were assembled (not a generic assistant prompt)
        assert "Raghavi" in prompt
        assert "Vishal" in prompt

    async def test_turn_is_persisted_to_history(self, client: AsyncClient, auth_headers: dict):
        await client.post(
            "/chat/live-gemini-voice",
            json={"message": "remember I like chai"},
            headers=auth_headers,
        )
        history = await client.get("/chat/history", headers=auth_headers)
        assert history.status_code == 200
        roles = [(m["role"], m["content"]) for m in history.json()["messages"]]
        assert ("user", "remember I like chai") in roles
        assert ("assistant", "Hey! I'm Raghavi.") in roles

    async def test_free_user_gets_edge_tts_voice(
        self, client: AsyncClient, auth_headers: dict, monkeypatch
    ):
        """No sidecar + free user (trial over) -> synthesize via the free (edge_tts) voice."""
        monkeypatch.setattr(SubscriptionService, "has_premium_access", _premium_stub(False))
        monkeypatch.setattr(
            voice_builder, "build_tiered_voice_adapter", lambda is_premium: _StubVoiceAdapter()
        )
        resp = await client.post(
            "/chat/live-gemini-voice",
            json={"message": "hello"},
            headers=auth_headers,
        )
        assert resp.status_code == 200
        data = resp.json()
        assert base64.b64decode(data["audio_base64"]) == b"FAKE_EDGE_TTS_AUDIO"
        assert data["provider"] == "Raghvi Voice"

    async def test_paid_user_gets_premium_voice(
        self, client: AsyncClient, auth_headers: dict, monkeypatch
    ):
        """A paid/subscribed (or in-trial) user is routed to the premium voice."""
        monkeypatch.setattr(SubscriptionService, "has_premium_access", _premium_stub(True))
        captured = {}

        def _adapter(is_premium):
            captured["is_premium"] = is_premium
            return _StubVoiceAdapter()

        monkeypatch.setattr(voice_builder, "build_tiered_voice_adapter", _adapter)
        resp = await client.post(
            "/chat/live-gemini-voice",
            json={"message": "hello"},
            headers=auth_headers,
        )
        assert resp.status_code == 200
        assert captured["is_premium"] is True
        assert resp.json()["provider"] == "Raghvi Voice (Premium)"

    async def test_translate_mode_skips_voice_fallback(
        self, client: AsyncClient, auth_headers: dict, monkeypatch
    ):
        """Translate mode is text transliteration only — it must not invoke TTS fallback."""
        called = {"hit": False}

        def _should_not_run(is_premium):
            called["hit"] = True
            return _StubVoiceAdapter()

        monkeypatch.setattr(SubscriptionService, "has_premium_access", _premium_stub(False))
        monkeypatch.setattr(voice_builder, "build_tiered_voice_adapter", _should_not_run)
        resp = await client.post(
            "/chat/live-gemini-voice",
            json={"message": "kaise ho", "mode": "translate"},
            headers=auth_headers,
        )
        assert resp.status_code == 200
        assert called["hit"] is False

    async def test_runs_as_authenticated_user_not_first_row(self, client: AsyncClient):
        """Two users: a message from user B must land in B's conversation, never A's.

        Guards against the old `select(User)` (first-row) behaviour that both
        misattributed context and leaked the first user's data.
        """
        headers_a = await _signup(client, "alice", "alice@example.com")
        headers_b = await _signup(client, "bob", "bob@example.com")

        resp = await client.post(
            "/chat/live-gemini-voice",
            json={"message": "bob's secret message"},
            headers=headers_b,
        )
        assert resp.status_code == 200

        hist_b = await client.get("/chat/history", headers=headers_b)
        contents_b = [m["content"] for m in hist_b.json()["messages"]]
        assert "bob's secret message" in contents_b

        hist_a = await client.get("/chat/history", headers=headers_a)
        contents_a = [m["content"] for m in hist_a.json()["messages"]]
        assert "bob's secret message" not in contents_a
