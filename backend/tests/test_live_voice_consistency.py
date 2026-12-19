"""Live voice (the app's default chat mode) stays the same Raghvi as text chat (Module 9):

- when Gemini fails, the reply comes from the same provider failover chain as /chat/send,
  with the same persona and history;
- when every provider fails, the app gets an honest error and nothing fake is saved
  (it used to answer with, and store, a canned "main Raghvi hoon" line every time);
- the server no longer posts to a voice URL supplied by the client.
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import AsyncClient

import app.services.ai.providers.gemini as gemini_module
import app.services.voice.voice_adapter_builder as voice_builder
from app.services.ai.errors import AIProviderFailureError
from app.services.subscription_service import SubscriptionService
from tests.test_live_voice_stream import _parse_sse

pytestmark = pytest.mark.asyncio

CHAIN_REPLY = (
    "<emotion>happy</emotion><voice_text>हाँ, याद है!</voice_text><chat_text>Yes!</chat_text>"
)


class _BrokenGemini:
    def __init__(self, *args, **kwargs):
        pass

    async def send_message(self, *args, **kwargs):
        raise RuntimeError("quota exceeded")

    async def send_message_stream(self, *args, **kwargs):
        raise RuntimeError("quota exceeded")
        yield ""  # pragma: no cover  (makes this an async generator)


class _Voice:
    async def synthesize_speech(self, request):
        return MagicMock(audio_data=b"AUDIO", audio_format="wav")


async def _premium(*args, **kwargs):
    return False


@pytest.fixture(autouse=True)
def _providers(monkeypatch):
    monkeypatch.setattr(gemini_module, "GeminiAdapter", _BrokenGemini)
    monkeypatch.setattr(voice_builder, "build_tiered_voice_adapter", lambda premium: _Voice())
    monkeypatch.setattr(SubscriptionService, "has_premium_access", _premium)


def _chain(reply=CHAIN_REPLY, error=None):
    client = MagicMock()
    client.send_message = AsyncMock(
        side_effect=error, return_value=None if error else (reply, 9, "groq")
    )
    return patch("app.services.ai.client.get_ai_client", return_value=client), client


async def _history(client: AsyncClient, headers: dict) -> list[str]:
    resp = await client.get("/chat/history", headers=headers)
    return [m["content"] for m in resp.json()["messages"]]


@pytest.mark.parametrize("path", ["/chat/live-gemini-voice", "/chat/live-gemini-voice/stream"])
async def test_gemini_failure_fails_over_with_the_same_persona(
    client: AsyncClient, auth_headers: dict, path: str
):
    patcher, chain = _chain()
    with patcher:
        resp = await client.post(
            path, json={"message": "do you remember me?"}, headers=auth_headers
        )
    assert resp.status_code == 200, resp.text
    if path.endswith("stream"):
        done = _parse_sse(resp.text)[-1]
        assert done[0] == "done" and done[1]["assistant_message"] == "Yes!"
    else:
        assert resp.json()["assistant_message"] == "Yes!"
    prompt = chain.send_message.await_args.kwargs["system_prompt"]
    assert "Raghavi" in prompt and "Vishal" in prompt  # the full persona, not a stub
    assert "Yes!" in await _history(client, auth_headers)


async def test_all_providers_down_is_an_honest_error_and_nothing_is_saved(
    client: AsyncClient, auth_headers: dict
):
    patcher, _ = _chain(error=AIProviderFailureError("all down"))
    with patcher:
        resp = await client.post(
            "/chat/live-gemini-voice", json={"message": "hello?"}, headers=auth_headers
        )
    assert resp.status_code == 503
    assert "couldn't think of a reply" in resp.json()["detail"]
    assert await _history(client, auth_headers) == []


async def test_stream_all_providers_down_says_do_not_resend(
    client: AsyncClient, auth_headers: dict
):
    patcher, _ = _chain(error=AIProviderFailureError("all down"))
    with patcher:
        resp = await client.post(
            "/chat/live-gemini-voice/stream", json={"message": "hello?"}, headers=auth_headers
        )
    events = _parse_sse(resp.text)
    assert [k for k, _ in events] == ["meta", "error"]
    assert events[-1][1]["retryable"] is False
    assert await _history(client, auth_headers) == []


async def test_live_voice_sees_the_same_history_window_as_text_chat(
    client: AsyncClient, auth_headers: dict
):
    from app.api.chat import LIVE_HISTORY_LIMIT

    for i in range(10):  # 20 stored messages
        patcher, _ = _chain(reply=f"<chat_text>reply {i}</chat_text>")
        with patcher:
            await client.post(
                "/chat/live-gemini-voice", json={"message": f"msg {i}"}, headers=auth_headers
            )
    patcher, chain = _chain()
    with patcher:
        await client.post("/chat/live-gemini-voice", json={"message": "now"}, headers=auth_headers)
    sent = chain.send_message.await_args.kwargs["messages"]
    assert len(sent) == LIVE_HISTORY_LIMIT + 1  # history plus the new message
    assert sent[-1] == {"role": "user", "content": "now"}


async def test_client_supplied_voice_url_is_ignored(client: AsyncClient, auth_headers: dict):
    import httpx

    real_post = httpx.AsyncClient.post
    urls: list[str] = []

    async def recording_post(self, url, *args, **kwargs):
        urls.append(str(url))
        return await real_post(self, url, *args, **kwargs)

    patcher, _ = _chain()
    with patcher, patch.object(httpx.AsyncClient, "post", recording_post):
        resp = await client.post(
            "/chat/live-gemini-voice",
            json={"message": "hi", "sidecar_url": "http://169.254.169.254/latest"},
            headers=auth_headers,
        )
    assert resp.status_code == 200
    assert not any("169.254" in u for u in urls)
