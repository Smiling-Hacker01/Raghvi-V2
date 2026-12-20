"""WhatsApp requests: Raghvi reads only what the phone captured, never invents a reply, and
never claims a message was sent (Module 5)."""

from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import AsyncClient

from app.services.whatsapp_commands import parse_whatsapp_command


def cmd(text: str):
    result = parse_whatsapp_command(text)
    assert result is not None, f"not recognised: {text!r}"
    return result


# --- parsing ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "contact", "message"),
    [
        (
            "Rahul ko whatsapp pe bol do ki main 10 minute late hoon",
            "Rahul",
            "Main 10 minute late hoon",
        ),
        (
            "reply to Rahul on whatsapp saying I will call you tonight",
            "Rahul",
            "I will call you tonight",
        ),
        ("send a whatsapp message to Priya Sharma: see you at 5", "Priya Sharma", "See you at 5"),
        ("tell mom on whatsapp that I reached home", "mom", "I reached home"),
        ("mummy ko message bhej do ki khana kha liya", "mummy", "Khana kha liya"),
        ("message Rahul that I am outside", "Rahul", "I am outside"),
        ("can you text Priya saying call me", "Priya", "Call me"),
        ("whatsapp Rahul: on my way", "Rahul", "On my way"),
        (
            'whatsapp Amit "running late, start without me"',
            "Amit",
            "running late, start without me",
        ),
    ],
)
def test_send_uses_the_users_own_words(text, contact, message):
    c = cmd(text)
    assert c.kind == "send"
    assert c.contact == contact
    assert c.message == message


@pytest.mark.parametrize(
    ("text", "contact"),
    [
        ("Priya ka message aaya kya?", "Priya"),
        ("check whatsapp from Priya", "Priya"),
        ("what did Rahul say on whatsapp", "Rahul"),
        ("Rahul ne kya bola whatsapp pe", "Rahul"),
        ("any new whatsapp messages?", None),
    ],
)
def test_check_requests(text, contact):
    c = cmd(text)
    assert c.kind == "check"
    assert c.contact == contact


def test_send_without_words_asks_instead_of_inventing():
    c = cmd("reply to rahul on whatsapp")
    assert c.kind == "needs_detail"
    assert "what the message should say" in c.question
    assert "Do not suggest or write one" in c.question


def test_send_without_recipient_asks_who():
    c = cmd("whatsapp karo")
    assert c.kind == "needs_detail"
    assert "to whom" in c.question


def test_business_account_target():
    c = cmd("Check business whatsapp messages from Acme")
    assert (c.kind, c.contact, c.account_label) == ("check", "Acme", "business")


@pytest.mark.parametrize(
    "text",
    [
        "this message is too long to read",
        "I got a message from Rahul",
        "let's chat about life",
        "send message",
        "hello",
        "",
    ],
)
def test_not_whatsapp_commands(text):
    assert parse_whatsapp_command(text) is None


# --- endpoints -------------------------------------------------------------------------


async def _seed(client, headers, **overrides):
    body = {
        "channel": "whatsapp",
        "sender": "Rahul",
        "sender_name": "Rahul",
        "body": "Kahan ho?",
        "thread_id": "Rahul",
        "account_label": "WhatsApp (Personal)",
        "received_at": "2026-12-19T10:15:00+05:30",
    }
    body.update(overrides)
    return await client.post("/communications/seed", headers=headers, json=body)


@pytest.mark.asyncio
async def test_seed_deduplicates_reposted_notifications(client: AsyncClient, auth_headers: dict):
    first = await _seed(client, auth_headers)
    again = await _seed(client, auth_headers)
    assert first.status_code == 201
    assert first.json()["status"] == "seeded"
    assert again.json() == {"id": first.json()["id"], "status": "duplicate"}

    # Same text at a different time is a new message.
    later = await _seed(client, auth_headers, received_at="2026-12-19T10:20:00+05:30")
    assert later.json()["status"] == "seeded"

    msgs = (await client.get("/communications/whatsapp?sender=Rahul", headers=auth_headers)).json()
    assert len(msgs) == 2
    # The notification's own time is stored (as UTC), not the upload time.
    assert any(m["received_at"].startswith("2026-12-19T04:45") for m in msgs)


def _mock_ai():
    ai = MagicMock()
    ai.send_message = AsyncMock(
        return_value=(
            "<emotion>warm</emotion><voice_text>Theek hai.</voice_text>"
            "<chat_text>Here's the draft — tap Send to send it.</chat_text>",
            9,
            "mock_ai",
        )
    )
    return ai


@pytest.mark.asyncio
async def test_check_lists_only_captured_messages(client: AsyncClient, auth_headers: dict):
    await _seed(client, auth_headers, body="Kal milte hain?")
    ai = _mock_ai()
    with patch("app.services.chat.get_ai_client", return_value=ai):
        resp = await client.post(
            "/chat/send", headers=auth_headers, json={"content": "Rahul ka message aaya kya?"}
        )
    assert resp.status_code == 200
    assert resp.json()["action_proposal"] is None
    prompt = ai.send_message.call_args.kwargs["system_prompt"]
    assert "[WHATSAPP: CAPTURED MESSAGES (from Rahul)]" in prompt
    assert "Kal milte hain?" in prompt
    assert "only sees WhatsApp messages that arrived as notifications" in prompt


@pytest.mark.asyncio
async def test_check_with_nothing_captured_says_so(client: AsyncClient, auth_headers: dict):
    ai = _mock_ai()
    with patch("app.services.chat.get_ai_client", return_value=ai):
        await client.post(
            "/chat/send",
            headers={**auth_headers, "X-Raghvi-Device-Access": "whatsapp_notifications=on"},
            json={"content": "what did Neha say on whatsapp"},
        )
    prompt = ai.send_message.call_args.kwargs["system_prompt"]
    assert "[WHATSAPP: NO CAPTURED MESSAGES FROM NEHA]" in prompt
    assert "do not guess or invent messages" in prompt


@pytest.mark.asyncio
async def test_send_returns_confirmable_action_for_known_chat(
    client: AsyncClient, auth_headers: dict
):
    await _seed(client, auth_headers)
    ai = _mock_ai()
    with patch("app.services.chat.get_ai_client", return_value=ai):
        resp = await client.post(
            "/chat/send",
            headers=auth_headers,
            json={"content": "Rahul ko whatsapp pe bol do ki main 10 minute late hoon"},
        )
    action = resp.json()["action_proposal"]
    assert action == {
        "action_type": "send_whatsapp_message",
        "parameters": {
            "contact": "Rahul",
            "message": "Main 10 minute late hoon",
            "conversation": "Rahul",
        },
        "description": "WhatsApp to Rahul",
        "status": "needs_confirmation",
    }
    prompt = ai.send_message.call_args.kwargs["system_prompt"]
    assert "[WHATSAPP: DRAFT READY — NOT SENT]" in prompt
    assert "Never say it was sent" in prompt


@pytest.mark.asyncio
async def test_send_to_unknown_contact_has_no_conversation(client: AsyncClient, auth_headers: dict):
    with patch("app.services.chat.get_ai_client", return_value=_mock_ai()):
        resp = await client.post(
            "/chat/send",
            headers=auth_headers,
            json={"content": "message Kabir on whatsapp that I'm outside"},
        )
    params = resp.json()["action_proposal"]["parameters"]
    assert params == {"contact": "Kabir", "message": "I'm outside"}


@pytest.mark.asyncio
async def test_send_without_words_returns_no_action(client: AsyncClient, auth_headers: dict):
    ai = _mock_ai()
    with patch("app.services.chat.get_ai_client", return_value=ai):
        resp = await client.post(
            "/chat/send", headers=auth_headers, json={"content": "reply to Rahul on whatsapp"}
        )
    assert resp.json()["action_proposal"] is None
    assert "[WHATSAPP: NEEDS DETAIL]" in ai.send_message.call_args.kwargs["system_prompt"]


@pytest.mark.asyncio
async def test_lookup_failure_is_reported_not_guessed(client: AsyncClient, auth_headers: dict):
    ai = _mock_ai()
    with (
        patch("app.services.chat.get_ai_client", return_value=ai),
        patch(
            "app.services.communication_service.CommunicationService.get_whatsapp_messages",
            AsyncMock(side_effect=RuntimeError("db down")),
        ),
    ):
        resp = await client.post(
            "/chat/send",
            headers={**auth_headers, "X-Raghvi-Device-Access": "whatsapp_notifications=on"},
            json={"content": "check whatsapp from Priya"},
        )
    assert resp.status_code == 200
    assert "[WHATSAPP: LOOKUP FAILED]" in ai.send_message.call_args.kwargs["system_prompt"]


def test_received_at_parsing_reference():
    # Guard for the dedupe test's expected UTC conversion.
    ts = datetime.fromisoformat("2026-12-19T10:15:00+05:30").astimezone(UTC)
    assert (ts.hour, ts.minute) == (4, 45)


@pytest.mark.parametrize(
    "text",
    [
        "schedule a meeting with Rahul tomorrow at 4 pm and whatsapp him the link",
        "book a call with Priya on friday and message her on whatsapp",
        "remember to message Rahul on whatsapp",
        "forget my whatsapp number",
        "remember that Rahul's whatsapp is his work number",
    ],
)
def test_meeting_memory_and_reminder_requests_take_precedence(text):
    assert parse_whatsapp_command(text) is None


@pytest.mark.asyncio
async def test_check_with_access_off_asks_to_turn_it_on(client: AsyncClient, auth_headers: dict):
    ai = _mock_ai()
    with patch("app.services.chat.get_ai_client", return_value=ai):
        await client.post(
            "/chat/send",
            headers={**auth_headers, "X-Raghvi-Device-Access": "whatsapp_notifications=off"},
            json={"content": "koi whatsapp message aaya kya"},
        )
    prompt = ai.send_message.call_args.kwargs["system_prompt"]
    assert "[WHATSAPP: NOT CONNECTED]" in prompt
    assert "Settings → Permissions → WhatsApp notification access" in prompt
    assert "like a close friend would" in prompt


@pytest.mark.asyncio
async def test_old_app_with_nothing_ever_received_says_probably_off(
    client: AsyncClient, auth_headers: dict
):
    ai = _mock_ai()
    with patch("app.services.chat.get_ai_client", return_value=ai):
        await client.post(
            "/chat/send", headers=auth_headers, json={"content": "koi whatsapp message aaya kya"}
        )
    assert "[WHATSAPP: NOTHING RECEIVED YET]" in ai.send_message.call_args.kwargs["system_prompt"]


@pytest.mark.asyncio
async def test_send_with_access_off_still_drafts_and_explains(
    client: AsyncClient, auth_headers: dict
):
    ai = _mock_ai()
    with patch("app.services.chat.get_ai_client", return_value=ai):
        resp = await client.post(
            "/chat/send",
            headers={**auth_headers, "X-Raghvi-Device-Access": "whatsapp_notifications=off"},
            json={"content": "Rahul ko whatsapp pe bol do ki main 10 minute late hoon"},
        )
    assert resp.json()["action_proposal"]["action_type"] == "send_whatsapp_message"
    assert (
        "open WhatsApp with this message filled in"
        in (ai.send_message.call_args.kwargs["system_prompt"])
    )


@pytest.mark.parametrize(
    "header, expected",
    [
        ("whatsapp_notifications=on", {"whatsapp_notifications": True}),
        ("whatsapp_notifications=off; x=1", {"whatsapp_notifications": False, "x": True}),
        ("whatsapp_notifications=maybe", {}),
        (None, {}),
    ],
)
def test_device_access_header_parsing(header, expected):
    from app.core.device_access import parse_device_access

    assert parse_device_access(header) == expected
