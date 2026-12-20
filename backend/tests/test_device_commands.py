"""Alarm and timer requests become phone actions, and Raghvi never claims they are done.

Module 6: alarms live in the phone's Clock app. The backend recognises the request and
returns a ``device_action`` (action_proposal) for the app to run; it stores nothing.
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import AsyncClient

import app.services.ai.providers.gemini as gemini_module
import app.services.voice.voice_adapter_builder as voice_builder
from app.services.device_commands import (
    MAX_TIMER_SECONDS,
    parse_device_command,
    parse_duration_seconds,
)


def cmd(text: str):
    result = parse_device_command(text)
    assert result is not None, f"not recognised: {text!r}"
    return result


# --- alarms ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "hour", "minute"),
    [
        ("Set an alarm for 6:30 am", 6, 30),
        ("set alarm at 7 PM", 19, 0),
        ("alarm 18:30", 18, 30),
        ("can you set an alarm at 06:00?", 6, 0),
        ("wake me up at 5:45 tomorrow morning", 5, 45),
        ("alarm at 6 in the morning", 6, 0),
        ("subah 6 baje ka alarm laga do", 6, 0),
        ("shaam 7 baje alarm lagao", 19, 0),
        ("dopahar 2 baje alarm", 14, 0),
        ("raat 10 baje alarm laga do", 22, 0),
        ("raat 2 baje ka alarm", 2, 0),
        ("saade 6 subah alarm", 6, 30),
        ("sava 7 baje subah alarm laga do", 7, 15),
        ("paune 8 baje subah alarm", 7, 45),
        ("Tum mujhe 7 baje shaam jaga dena", 19, 0),
        ("12 am alarm", 0, 0),
        ("12 pm alarm set karo", 12, 0),
        ("सुबह 6 बजे का अलार्म लगा दो", 6, 0),
    ],
)
def test_alarm_time_is_resolved(text, hour, minute):
    c = cmd(text)
    assert c.kind == "set_alarm"
    assert c.parameters["hour"] == hour
    assert c.parameters["minute"] == minute


@pytest.mark.parametrize("text", ["6 baje alarm laga do", "set an alarm for 6", "alarm at 7:30"])
def test_hour_without_am_pm_is_asked_not_guessed(text):
    c = cmd(text)
    assert c.kind == "needs_detail"
    assert c.action_dict() is None
    assert "AM or PM" in c.question


def test_alarm_without_time_asks_for_one():
    c = cmd("alarm laga do")
    assert c.kind == "needs_detail"
    assert "what time" in c.question


@pytest.mark.parametrize(
    ("text", "label"),
    [
        ("alarm at 7 pm for gym", "gym"),
        ("alarm at 6 in the morning to take medicine", "take medicine"),
        ("raat 10 baje alarm lagao dawai ke liye", "dawai"),
        ("gym ke liye subah 6 baje alarm laga do", "gym"),
        ("subah 5 baje meeting prep ke liye alarm", "meeting prep"),
    ],
)
def test_alarm_label(text, label):
    assert cmd(text).parameters["label"] == label


def test_alarm_without_label_has_no_label_key():
    assert "label" not in cmd("Set an alarm for 6:30 am").parameters


@pytest.mark.parametrize(
    ("text", "days"),
    [
        ("set alarm every day at 6 am", [1, 2, 3, 4, 5, 6, 7]),
        ("roz subah 6 baje alarm", [1, 2, 3, 4, 5, 6, 7]),
        ("set alarm every weekday at 7 am", [2, 3, 4, 5, 6]),
        ("alarm at 9 am on weekends", [1, 7]),
        ("har somvar 8 baje subah alarm", [2]),
        ("alarm every monday and friday at 7 am", [2, 6]),
    ],
)
def test_repeating_alarm_days_use_android_calendar_numbers(text, days):
    assert cmd(text).parameters["days"] == days


def test_one_off_alarm_has_no_days():
    assert "days" not in cmd("alarm at 7 am tomorrow").parameters


@pytest.mark.parametrize(
    ("text", "minutes"),
    [
        ("alarm in 20 minutes", 20),
        ("20 minute baad alarm laga do", 20),
        ("wake me up in 2 hours", 120),
        ("set an alarm in half an hour", 30),
    ],
)
def test_relative_alarm_is_resolved_on_the_phone(text, minutes):
    c = cmd(text)
    assert c.kind == "set_alarm"
    # Minutes from now, not a server-side clock time: the phone uses its own timezone.
    assert c.parameters == {"in_minutes": minutes}


# --- timers ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "seconds"),
    [
        ("set a timer for 10 minutes", 600),
        ("10 minute ka timer laga do", 600),
        ("do ghante ka timer", 7200),
        ("timer for 1 hour 30 minutes", 5400),
        ("half an hour timer", 1800),
        ("dedh ghante ka timer lagao", 5400),
        ("aadha ghanta timer", 1800),
        ("timer 45 sec", 45),
        ("start a 5m timer", 300),
        ("टाइमर 10 मिनट", 600),
    ],
)
def test_timer_duration(text, seconds):
    c = cmd(text)
    assert c.kind == "set_timer"
    assert c.parameters["seconds"] == seconds


def test_timer_label():
    c = cmd("timer for 12 minutes for pasta")
    assert c.parameters == {"seconds": 720, "label": "pasta"}
    assert cmd("pasta ke liye 10 minute ka timer").parameters["label"] == "pasta"


def test_timer_without_duration_asks():
    c = cmd("set a timer")
    assert c.kind == "needs_detail"
    assert "how long" in c.question


def test_timer_over_clock_limit_is_refused_honestly():
    c = cmd("set timer for 30 hours")
    assert c.kind == "needs_detail"
    assert "24 hours" in c.question
    assert parse_duration_seconds("24 hours") == MAX_TIMER_SECONDS


def test_laga_do_is_not_read_as_two():
    # "do" means "two" only before a unit; "laga do" is a request word.
    assert cmd("10 minute ka timer laga do").parameters["seconds"] == 600


# --- show / dismiss / edit -------------------------------------------------------------


@pytest.mark.parametrize("text", ["stop the timer", "timer band karo", "cancel my timer"])
def test_stop_timer(text):
    assert cmd(text).kind == "dismiss_timer"


def test_cancel_specific_alarm():
    c = cmd("cancel my 6:30 am alarm")
    assert c.kind == "dismiss_alarm"
    assert c.parameters == {"hour": 6, "minute": 30}


@pytest.mark.parametrize("text", ["delete my alarm", "alarm hata do", "turn off the alarm at 6"])
def test_unspecified_or_ambiguous_dismiss_opens_list_instead_of_guessing(text):
    c = cmd(text)
    assert c.kind == "show_alarms"
    assert c.parameters["reason"] == "dismiss"


@pytest.mark.parametrize(
    "text", ["what time is my alarm", "show my alarms", "kya mera alarm laga hai"]
)
def test_alarm_status_questions_open_alarm_list(text):
    assert cmd(text).kind == "show_alarms"


def test_edit_alarm_opens_list_because_android_has_no_edit_intent():
    c = cmd("change my alarm to 7")
    assert c.kind == "show_alarms"
    assert c.parameters["reason"] == "edit"


# --- not commands ----------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "why didn't my alarm ring this morning",
        "alarm clock kharidna hai",
        "how do I set an alarm on my watch",
        "the fire alarm went off at work",
        "I set a timer yesterday and forgot",
        "hello, how are you?",
        "",
        "   ",
    ],
)
def test_conversation_about_alarms_is_not_a_command(text):
    assert parse_device_command(text) is None


# --- action payload & reply grounding --------------------------------------------------


def test_action_payload_shape():
    action = cmd("alarm at 7 pm for gym").action_dict()
    assert action == {
        "action_type": "set_alarm",
        "parameters": {"hour": 19, "minute": 0, "label": "gym"},
        "description": "7:00 PM (gym)",
        "status": "device_pending",
    }


def test_prompt_context_never_lets_reply_claim_success():
    ctx = cmd("set a timer for 10 minutes").prompt_context()
    assert "[DEVICE ACTION: SET_TIMER]" in ctx
    assert "never say it is already set" in ctx
    ctx = cmd("6 baje alarm laga do").prompt_context()
    assert "[DEVICE ACTION: NEEDS DETAIL]" in ctx
    assert "Nothing has been set" in ctx


# --- endpoints -------------------------------------------------------------------------


def _mock_ai():
    ai = MagicMock()
    ai.send_message = AsyncMock(
        return_value=(
            "<emotion>happy</emotion><voice_text>Setting it on your phone.</voice_text>"
            "<chat_text>Setting it on your phone now.</chat_text>",
            12,
            "mock_ai",
        )
    )
    return ai


@pytest.mark.asyncio
async def test_chat_send_returns_device_action_and_grounds_prompt(
    client: AsyncClient, auth_headers: dict
):
    ai = _mock_ai()
    with patch("app.services.chat.get_ai_client", return_value=ai):
        resp = await client.post(
            "/chat/send",
            headers=auth_headers,
            json={"content": "subah 6 baje gym ke liye alarm laga do"},
        )
    assert resp.status_code == 200, resp.text
    action = resp.json()["action_proposal"]
    assert action["action_type"] == "set_alarm"
    assert action["parameters"] == {"hour": 6, "minute": 0, "label": "gym"}
    system_prompt = ai.send_message.call_args.kwargs["system_prompt"]
    assert "[DEVICE ACTION: SET_ALARM]" in system_prompt


@pytest.mark.asyncio
async def test_chat_send_ambiguous_alarm_returns_no_action(client: AsyncClient, auth_headers: dict):
    ai = _mock_ai()
    with patch("app.services.chat.get_ai_client", return_value=ai):
        resp = await client.post(
            "/chat/send", headers=auth_headers, json={"content": "6 baje alarm laga do"}
        )
    assert resp.status_code == 200
    assert resp.json()["action_proposal"] is None
    assert "[DEVICE ACTION: NEEDS DETAIL]" in ai.send_message.call_args.kwargs["system_prompt"]


@pytest.mark.asyncio
async def test_chat_send_plain_message_has_no_action(client: AsyncClient, auth_headers: dict):
    with patch("app.services.chat.get_ai_client", return_value=_mock_ai()):
        resp = await client.post("/chat/send", headers=auth_headers, json={"content": "hi there"})
    assert resp.status_code == 200
    assert resp.json()["action_proposal"] is None


class _StubGemini:
    last_system_prompt: str | None = None

    def __init__(self, *args, **kwargs):
        pass

    async def send_message(self, messages, system_prompt, max_tokens=2000, temperature=0.7):
        _StubGemini.last_system_prompt = system_prompt
        return (
            "<emotion>happy</emotion><voice_text>Timer laga rahi hoon.</voice_text>"
            "<chat_text>Starting a 10 minute timer on your phone.</chat_text>",
            7,
        )


@pytest.mark.asyncio
class _SilentVoice:
    """Voice adapter stub: the timer test is about the action, not the audio."""

    async def synthesize_speech(self, request):
        return MagicMock(audio_data=b"", audio_format="wav")


async def test_live_voice_returns_timer_action(
    client: AsyncClient, auth_headers: dict, monkeypatch
):
    monkeypatch.setattr(gemini_module, "GeminiAdapter", _StubGemini)
    monkeypatch.setattr(voice_builder, "build_tiered_voice_adapter", lambda *a, **k: _SilentVoice())
    resp = await client.post(
        "/chat/live-gemini-voice",
        json={"message": "10 minute ka timer laga do"},
        headers=auth_headers,
    )
    assert resp.status_code == 200, resp.text
    action = resp.json()["action_proposal"]
    assert action["action_type"] == "set_timer"
    assert action["parameters"] == {"seconds": 600}
    assert "[DEVICE ACTION: SET_TIMER]" in (_StubGemini.last_system_prompt or "")


@pytest.mark.asyncio
async def test_chat_send_returns_meeting_card_for_confirmation(
    client: AsyncClient, auth_headers: dict
):
    """/chat/send carries the meeting proposal too, so the confirm card shows in text chat."""
    ai = _mock_ai()
    with (
        patch("app.services.chat.get_ai_client", return_value=ai),
        patch("app.services.account_status.has_google_calendar", AsyncMock(return_value=True)),
    ):
        resp = await client.post(
            "/chat/send",
            headers=auth_headers,
            json={"content": "schedule a meeting with rahul@example.com on 2099-03-10 at 4 pm"},
        )
    assert resp.status_code == 200, resp.text
    action = resp.json()["action_proposal"]
    assert action["action_type"] == "schedule_meeting"
    assert action["proposal_id"]
    assert action["meet_link"] is None  # only a real Calendar event can give one
    assert "rahul@example.com" in action["parameters"]["attendees"]


@pytest.mark.parametrize(
    "text",
    [
        "remember that my alarm should be at 6 am",
        "remember my gym timer is 45 minutes",
        "remind me to set an alarm",
        "remember to set a timer for the cake",
    ],
)
def test_memory_and_reminder_requests_are_not_also_device_actions(text):
    # One sentence must never trigger two actions (save a memory AND set an alarm).
    assert parse_device_command(text) is None
