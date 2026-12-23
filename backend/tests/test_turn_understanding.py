"""Raghvi understands requests with Gemini, and carries them out only with real data.

Gemini's form is stubbed here (no network): these tests lock in how a form becomes the
existing commands, the checks on what Gemini returns, the fallback to the pattern
parsers, and sharing a real meeting link on WhatsApp.
"""

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from httpx import AsyncClient

import app.services.request_understanding as understanding
from app.models.action import ActionProposal
from app.models.conversation import Conversation
from app.models.message import Message
from app.services.request_understanding import (
    UnderstoodRequest,
    build_prompt,
    parse_reply,
    understand_request,
)
from app.services.turn_requests import (
    CHECKING_CALENDAR,
    CHECKING_MAIL,
    FINDING_LINK,
    carry_out,
    find_meeting_link,
    from_understanding,
    grounded,
    understand_turn,
)

NOW = datetime(2026, 12, 20, 10, 0, tzinfo=UTC)


def form(**kw) -> UnderstoodRequest:
    return UnderstoodRequest(**kw)


# ── Reading Gemini's reply ───────────────────────────────────────────────────


def test_reply_parsing_is_strict():
    assert parse_reply("not json") is None
    assert parse_reply("[1, 2]") is None
    assert parse_reply(json.dumps({"action": "launch_rocket"})).action == "none"
    assert parse_reply(json.dumps({"action": "set_timer", "timer_seconds": "abc"})) is None
    ok = parse_reply(json.dumps({"action": "check_email", "sender": "HR"}))
    assert ok.action == "check_email" and ok.sender == "HR"


def test_prompt_has_the_dates_the_conversation_and_recent_meetings():
    prompt = build_prompt(
        [
            {"role": "user", "content": "Rahul ke saath meeting rakh do"},
            {"role": "assistant", "content": "Kab rakhun?"},
            {"role": "user", "content": "kal 4 baje"},
        ],
        NOW,
        "Asia/Kolkata",
        ["Design review · Mon 21 Dec 2026 at 4:00 PM IST · rahul@x.com"],
    )
    assert "2026-12-21 Monday (tomorrow, kal)" in prompt
    assert "Raghvi: Kab rakhun?" in prompt
    assert prompt.rstrip().endswith("User: kal 4 baje")
    assert "Design review · Mon 21 Dec" in prompt


async def test_understanding_is_skipped_without_a_key(monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "gemini_api_key", "")
    assert await understand_request([{"role": "user", "content": "hi"}], NOW, "UTC") is None


@pytest.fixture
def gemini_on(monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "gemini_api_key", "test-key")
    monkeypatch.setattr(get_settings(), "request_understanding_enabled", True)


async def test_failures_and_slowness_fall_back(gemini_on, monkeypatch):
    convo = [{"role": "user", "content": "koi mail aayi?"}]
    monkeypatch.setattr(understanding, "_ask_gemini", AsyncMock(side_effect=RuntimeError("503")))
    assert await understand_request(convo, NOW, "UTC") is None

    async def slow(*a):
        import asyncio

        await asyncio.sleep(5)

    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "request_understanding_timeout_seconds", 0.05)
    monkeypatch.setattr(understanding, "_ask_gemini", slow)
    assert await understand_request(convo, NOW, "UTC") is None

    busy_once = AsyncMock(
        side_effect=[RuntimeError("503 UNAVAILABLE"), '{"action": "check_email"}']
    )
    monkeypatch.setattr(understanding, "_ask_gemini", busy_once)
    monkeypatch.setattr(get_settings(), "request_understanding_timeout_seconds", 5)
    assert (await understand_request(convo, NOW, "UTC")).action == "check_email"
    assert busy_once.await_count == 2  # busy once, then answered


# ── Form -> commands ─────────────────────────────────────────────────────────


def test_alarm_form_becomes_a_phone_alarm():
    req = from_understanding(
        form(action="set_alarm", time="6:30 am", repeat_days=["monday", "Friday"], label="gym"),
        ["har monday friday subah 6:30 gym ka alarm"],
    )
    assert req.kind == "device"
    assert req.payload.kind == "set_alarm"
    assert req.payload.parameters == {"hour": 6, "minute": 30, "days": [2, 6], "label": "gym"}


def test_alarm_without_morning_or_evening_is_asked():
    req = from_understanding(form(action="set_alarm", time="6 baje"), ["6 baje alarm"])
    assert req.payload.kind == "needs_detail"
    assert "AM or PM" in req.payload.question
    req = from_understanding(form(action="set_alarm"), ["alarm laga do"])
    assert "what time" in req.payload.question


def test_timer_limits_and_alarm_list():
    assert from_understanding(
        form(action="set_timer", timer_seconds=600), []
    ).payload.parameters == {"seconds": 600}
    assert from_understanding(form(action="set_timer", timer_seconds=200000), []).payload.kind == (
        "needs_detail"
    )
    assert from_understanding(form(action="set_timer"), []).payload.kind == "needs_detail"
    off = from_understanding(form(action="cancel_alarm"), [])
    assert off.payload.kind == "show_alarms" and off.payload.parameters["reason"] == "dismiss"
    assert from_understanding(form(action="stop_timer"), []).payload.kind == "dismiss_timer"


def test_mail_forms_show_that_raghvi_is_checking():
    req = from_understanding(form(action="check_email", sender=" HR ", unread_only=True), [])
    assert req.kind == "comm" and req.status == CHECKING_MAIL
    assert req.payload == {
        "type": "check_email",
        "sender": "HR",
        "account_label": None,
        "unread_only": True,
    }


def test_meeting_form_splits_names_from_addresses():
    req = from_understanding(
        form(
            action="schedule_meeting",
            date="2026-12-21",
            time="4 pm",
            people=["Rahul", "priya@x.com"],
            emails=["rahul.k@x.com"],
        ),
        [],
    )
    assert req.status == CHECKING_CALENDAR
    intent = req.payload
    assert intent["kind"] == "meeting"
    assert intent["attendees"] == ["rahul.k@x.com", "priya@x.com"]
    assert intent["people"] == ["Rahul"]
    assert intent["title"] == "Meeting with Rahul"


def test_plain_event_never_invites_anyone():
    intent = from_understanding(
        form(action="add_calendar_event", title="Padhai", people=["Rahul"], duration_minutes=180),
        [],
    ).payload
    assert intent["kind"] == "event" and intent["no_invite"] is True
    assert intent["attendees"] == [] and intent["people"] == []
    assert intent["duration_minutes"] == 180
    huge = from_understanding(form(action="add_calendar_event", duration_minutes=5000), [])
    assert huge.payload["duration_minutes"] is None


def test_calendar_change_form_becomes_a_calendar_command():
    cmd = from_understanding(
        form(
            action="reschedule_event",
            event_people=["Rahul"],
            event_keywords=["Design"],
            event_time="3 pm",
            new_time="5 pm",
        ),
        [],
    ).payload
    assert cmd.kind == "reschedule"
    assert cmd.target.people == ["Rahul", "Design"] and cmd.target.keywords == []
    assert cmd.target.time == "3 pm" and cmd.new_time == "5 pm"
    view = from_understanding(form(action="view_calendar", date="2026-12-21", view_days=7), [])
    assert view.payload.kind == "view" and view.payload.view_days == 7


def test_remember_and_nothing_to_do():
    mem = from_understanding(form(action="remember", memory="meri meetings 4 ke baad"), [])
    assert mem.kind == "memory" and mem.payload.content == "meri meetings 4 ke baad"
    assert from_understanding(form(action="none"), []).kind == "none"


# ── WhatsApp: only the user's own words, and real links ──────────────────────


@pytest.mark.parametrize(
    ("message", "said", "ok"),
    [
        ("Main late hoon", "Rahul ko bol do ki main late hoon", True),
        ("I'm running 10 min late", "tell Amit I'm running 10 min late", True),
        ("मैं लेट हूँ", "राहुल को बोल दो कि मैं लेट हूँ", True),
        ("Kal party hai, zaroor aana!", "Rahul ko message karo", False),
        ("Happy birthday bro, have a great year", "Rahul ko wish kar do", False),
    ],
)
def test_message_must_be_the_users_words(message, said, ok):
    assert grounded(message, [said]) is ok


def test_invented_or_missing_words_are_asked_for():
    asked = from_understanding(
        form(action="send_whatsapp", contact="Rahul", message="Kal party hai, zaroor aana!"),
        ["Rahul ko message karo"],
    )
    assert asked.payload.kind == "needs_detail" and "what the message should say" in (
        asked.payload.question
    )
    nobody = from_understanding(form(action="send_whatsapp", message="hi"), ["hi bhej do"])
    assert "to whom" in nobody.payload.question
    sent = from_understanding(
        form(action="send_whatsapp", contact="Rahul", message="Main late hoon"),
        ["Rahul ko bol do ki main late hoon"],
    )
    assert sent.payload.kind == "send" and sent.payload.message == "Main late hoon"


def test_meeting_link_request_is_looked_up_not_written():
    req = from_understanding(
        form(
            action="send_whatsapp",
            contact="Rahul",
            message_is_meeting_link=True,
            meeting_hint="latest",
        ),
        ["abhi jo meeting schedule ki hai uska link whatsapp par Rahul ko bhej do"],
    )
    assert req.kind == "meeting_link" and req.status == FINDING_LINK
    assert req.payload.contact == "Rahul" and req.payload.hint == "latest"


def _meeting(user_id: str, title: str, link: str, age: timedelta, **extra) -> ActionProposal:
    p = ActionProposal(
        user_id=user_id,
        action_type="schedule_meeting",
        status="executed",
        description=title,
        parameters={
            "title": title,
            "when": "Mon 21 Dec 2026 at 4:00 PM IST",
            "meet_link": link,
            **extra,
        },
    )
    p.created_at = datetime.now(UTC).replace(tzinfo=None) - age
    return p


@pytest.fixture
def no_google(monkeypatch):
    monkeypatch.setattr(
        "app.services.turn_requests._upcoming_calendar_meetings", AsyncMock(return_value=[])
    )


async def test_meeting_link_picks_the_meeting_meant(test_session, user, no_google):
    uid = str(user.id)
    test_session.add(
        _meeting(
            uid,
            "Design review",
            "https://meet.google.com/aaa",
            timedelta(hours=3),
            attendees=["rahul@x.com"],
        )
    )
    test_session.add(
        _meeting(uid, "Budget sync", "https://meet.google.com/bbb", timedelta(minutes=5))
    )
    await test_session.commit()

    latest = await find_meeting_link("latest", uid, test_session, "UTC")
    assert latest["link"] == "https://meet.google.com/bbb"
    design = await find_meeting_link("design review", uid, test_session, "UTC")
    assert design["link"] == "https://meet.google.com/aaa"
    by_person = await find_meeting_link("rahul", uid, test_session, "UTC")
    assert by_person["title"] == "Design review"
    assert await find_meeting_link("standup", uid, test_session, "UTC") is None


async def test_sharing_a_meeting_link_drafts_whatsapp_with_the_real_link(
    test_session, user, no_google
):
    uid = str(user.id)
    test_session.add(
        _meeting(uid, "Budget sync", "https://meet.google.com/bbb", timedelta(minutes=5))
    )
    await test_session.commit()
    req = from_understanding(
        form(action="send_whatsapp", contact="Rahul", message_is_meeting_link=True),
        ["abhi wali meeting ka link Rahul ko bhej do"],
    )
    out = await carry_out(
        req, "abhi wali meeting ka link Rahul ko bhej do", uid, test_session, "UTC"
    )
    assert out.action["action_type"] == "send_whatsapp_message"
    assert out.action["parameters"]["contact"] == "Rahul"
    assert "https://meet.google.com/bbb" in out.action["parameters"]["message"]
    assert "taken from the real event" in out.context


async def test_no_meeting_means_no_made_up_link(test_session, user, no_google):
    req = from_understanding(
        form(action="send_whatsapp", contact="Rahul", message_is_meeting_link=True),
        ["link bhej do"],
    )
    out = await carry_out(req, "link bhej do", str(user.id), test_session, "UTC")
    assert out.action is None
    assert "NO MEETING LINK FOUND" in out.context and "Never make up a link" in out.context


# ── A whole turn ─────────────────────────────────────────────────────────────


async def _say(session, user, role: str, content: str, age: timedelta) -> None:
    from sqlalchemy import select

    convo = await session.scalar(select(Conversation).where(Conversation.user_id == str(user.id)))
    if convo is None:
        convo = Conversation(user_id=str(user.id), title="Conversation")
        session.add(convo)
        await session.flush()
    session.add(
        Message(
            conversation_id=convo.id,
            role=role,
            content=content,
            created_at=datetime.now(UTC).replace(tzinfo=None) - age,
        )
    )
    await session.commit()


async def test_gemini_sees_the_conversation_and_its_form_is_used(test_session, user, monkeypatch):
    await _say(test_session, user, "user", "Rahul ke saath meeting rakh do", timedelta(minutes=2))
    await _say(test_session, user, "assistant", "Kab rakhun?", timedelta(minutes=1))
    seen = {}

    async def fake(conversation, now, timezone, recent, open_tasks=None):
        seen["conversation"] = conversation
        return form(action="schedule_meeting", date="2026-12-21", time="4 baje", people=["Rahul"])

    monkeypatch.setattr(understanding, "understand_request", fake)
    turn = await understand_turn("kal 4 baje", str(user.id), test_session, "UTC")
    assert [t["content"] for t in seen["conversation"]] == [
        "Rahul ke saath meeting rakh do",
        "Kab rakhun?",
        "kal 4 baje",
    ]
    assert turn.understood_by == "gemini" and turn.kind == "comm"
    assert turn.payload["people"] == ["Rahul"]


async def test_without_gemini_the_parsers_still_work(test_session, user, monkeypatch):
    monkeypatch.setattr(understanding, "understand_request", AsyncMock(return_value=None))
    turn = await understand_turn(
        "kal subah 6 baje alarm laga do", str(user.id), test_session, "UTC"
    )
    assert turn.understood_by == "parsers"
    assert turn.kind == "device" and turn.payload.parameters == {"hour": 6, "minute": 0}


async def test_remember_from_gemini_is_saved(test_session, user, monkeypatch):
    monkeypatch.setattr(
        understanding,
        "understand_request",
        AsyncMock(return_value=form(action="remember", memory="I like masala chai in the morning")),
    )
    msg = "yaad rakhna ki mujhe subah masala chai pasand hai"
    turn = await understand_turn(msg, str(user.id), test_session, "UTC")
    out = await carry_out(turn, msg, str(user.id), test_session, "UTC")
    assert out.memory is not None and out.memory.outcome in ("saved", "pending_approval")


async def test_live_stream_shows_the_meeting_link_search(
    client: AsyncClient, auth_headers: dict, monkeypatch, no_google
):
    import app.services.ai.providers.gemini as gemini_module
    import app.services.voice.voice_adapter_builder as voice_builder
    from app.services.subscription_service import SubscriptionService

    class _Gemini:
        def __init__(self, *a, **k):
            pass

        async def send_message_stream(self, messages, system_prompt, **kwargs):
            yield "<voice_text>ठीक है</voice_text><chat_text>Okay</chat_text>"

    class _Voice:
        async def synthesize_speech(self, request):
            return SimpleNamespace(audio_data=b"A", audio_format="wav")

    monkeypatch.setattr(gemini_module, "GeminiAdapter", _Gemini)
    monkeypatch.setattr(voice_builder, "build_tiered_voice_adapter", lambda p: _Voice())
    monkeypatch.setattr(SubscriptionService, "has_premium_access", AsyncMock(return_value=False))
    monkeypatch.setattr(
        understanding,
        "understand_request",
        AsyncMock(
            return_value=form(action="send_whatsapp", contact="Rahul", message_is_meeting_link=True)
        ),
    )
    resp = await client.post(
        "/chat/live-gemini-voice/stream",
        json={"message": "abhi wali meeting ka link Rahul ko bhej do"},
        headers=auth_headers,
    )
    assert resp.status_code == 200
    assert f'"text": "{FINDING_LINK}"' in resp.text
    assert "event: done" in resp.text


def test_a_name_filed_as_a_title_word_still_finds_the_event():
    from app.services.calendar_commands import match_events

    event = SimpleNamespace(
        title="Budget sync",
        start=datetime(2026, 12, 21, 10, 0, tzinfo=UTC),
        attendees=["rahul.k@x.com"],
    )
    for f in (
        form(action="cancel_event", event_keywords=["Rahul"]),
        form(action="cancel_event", event_people=["Rahul"]),
        form(action="cancel_event", event_keywords=["budget"]),
    ):
        assert match_events([event], from_understanding(f, []).payload.target, "UTC") == [event]
    other = form(action="cancel_event", event_keywords=["Priya"])
    assert match_events([event], from_understanding(other, []).payload.target, "UTC") == []


async def test_what_raghvi_cant_do_is_said_honestly(test_session, user):
    req = from_understanding(form(action="unsupported", unsupported_what="book a cab"), [])
    assert req.kind == "unsupported"
    out = await carry_out(req, "cab book karo", str(user.id), test_session, "UTC")
    assert out.action is None
    assert "book a cab" in out.context and "Never say it is done" in out.context


# ── When Gemini can't be asked, the parsers cover the same requests ──────────


@pytest.mark.parametrize(
    "text,time",
    [
        ("kal subah saade chhe baje ka alarm laga do", {"hour": 6, "minute": 30}),
        ("paune aath baje shaam ko alarm", {"hour": 19, "minute": 45}),
        ("seven am alarm", {"hour": 7, "minute": 0}),
    ],
)
def test_clock_times_said_in_words(text, time):
    from app.services.device_commands import parse_device_command

    command = parse_device_command(text)
    assert command.kind == "set_alarm" and command.parameters == time


def test_hour_in_words_without_morning_or_evening_is_asked():
    from app.services.device_commands import parse_device_command

    assert parse_device_command("saat baje ka alarm laga do").kind == "needs_detail"
    # "do" is "two" only next to a clock word: "laga do" stays a request word.
    assert parse_device_command("do minute ka timer laga do").parameters == {"seconds": 120}


@pytest.mark.parametrize(
    "text,contact,hint",
    [
        (
            "abhi jo meeting schedule ki hai uska link whatsapp par Aadarsh ko bhej do",
            "Aadarsh",
            None,
        ),
        ("send the link of the meeting I just scheduled to Rahul on whatsapp", "Rahul", None),
        ("Priya wali meeting ka link Aadarsh ko bhej do", "Aadarsh", "Priya"),
        ("meeting ka link bhej do", "", None),
    ],
)
def test_meeting_link_request_without_gemini(text, contact, hint):
    from app.services.turn_requests import parse_meeting_link_request

    req = parse_meeting_link_request(text)
    assert (req.contact, req.hint) == (contact, hint)


@pytest.mark.parametrize(
    "text",
    [
        "schedule a meeting with Rahul and whatsapp him the link",
        "ye link dekho",
        "Rahul ko call karo",
    ],
)
def test_not_a_meeting_link_request(text):
    from app.services.turn_requests import parse_meeting_link_request

    assert parse_meeting_link_request(text) is None


async def test_meeting_link_without_gemini_drafts_the_real_link(
    test_session, user, monkeypatch, no_google
):
    monkeypatch.setattr(understanding, "understand_request", AsyncMock(return_value=None))
    uid = str(user.id)
    test_session.add(
        _meeting(uid, "Budget sync", "https://meet.google.com/bbb", timedelta(minutes=5))
    )
    await test_session.commit()
    msg = "abhi jo meeting schedule ki hai uska link whatsapp par Aadarsh ko bhej do"
    turn = await understand_turn(msg, uid, test_session, "UTC")
    assert turn.kind == "meeting_link" and turn.status == FINDING_LINK
    out = await carry_out(turn, msg, uid, test_session, "UTC")
    assert out.action["parameters"]["contact"] == "Aadarsh"
    assert "https://meet.google.com/bbb" in out.action["parameters"]["message"]

    asked = await understand_turn("meeting ka link bhej do", uid, test_session, "UTC")
    assert asked.kind == "whatsapp" and asked.payload.kind == "needs_detail"


@pytest.mark.parametrize(
    "reply,message",
    [
        ("bol do ki main 10 minute late hoon", "Main 10 minute late hoon"),
        ("I'm running late, sorry", "I'm running late, sorry"),
    ],
)
def test_the_message_given_after_raghvi_asks(reply, message):
    from app.services.command_text import whatsapp_message_answer
    from app.services.whatsapp_commands import parse_whatsapp_command

    text = whatsapp_message_answer("Rahul ko whatsapp karo", reply)
    command = parse_whatsapp_command(text)
    assert (command.kind, command.contact, command.message) == ("send", "Rahul", message)


def test_a_question_or_another_topic_is_not_the_message():
    from app.services.command_text import whatsapp_message_answer

    assert whatsapp_message_answer("Rahul ko whatsapp karo", "kya time hua?") is None
    assert whatsapp_message_answer("kya haal hai", "main late hoon") is None
    assert whatsapp_message_answer("Rahul ko whatsapp karo ki aa raha hoon", "ok") is None
    assert whatsapp_message_answer(None, "main late hoon") is None


async def test_whatsapp_follow_up_without_gemini(test_session, user, monkeypatch):
    monkeypatch.setattr(understanding, "understand_request", AsyncMock(return_value=None))
    await _say(test_session, user, "user", "Rahul ko whatsapp karo", timedelta(minutes=1))
    await _say(test_session, user, "assistant", "Kya bhejna hai?", timedelta(seconds=50))
    turn = await understand_turn(
        "bol do ki main 10 minute late hoon", str(user.id), test_session, "UTC"
    )
    assert turn.kind == "whatsapp" and turn.payload.kind == "send"
    assert turn.payload.message == "Main 10 minute late hoon"
