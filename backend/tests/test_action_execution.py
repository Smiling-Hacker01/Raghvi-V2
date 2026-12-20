"""Regression tests for Raghvi's real-world actions: alarms, meetings, invitations and
calendar events, from what the user says to what is executed and reported.

Covers the failures seen on a phone: Hindi-script commands not recognised, a reply that
claimed a meeting was scheduled when nothing ran, a refusal to set an alarm, raw
<emotion>/<voice_text> tags shown in chat, and duplicate execution on retry.
"""

import json
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

import aiohttp
import pytest
from fastapi import HTTPException

from app.models.action import ActionProposal
from app.models.communication import CommunicationItem
from app.models.connected_account import ConnectedAccount
from app.models.conversation import Conversation
from app.models.message import Message
from app.services.action_service import ActionService
from app.services.ai.prompt import build_system_prompt
from app.services.ai.reply_tags import split_persona_reply, strip_tags
from app.services.calendar_commands import parse_calendar_command
from app.services.command_text import command_text_for, follow_up_text, romanize_command
from app.services.communication_service import CommunicationService, google_event_id
from app.services.connected_account_service import ConnectedAccountService
from app.services.device_commands import parse_device_command, parse_duration_seconds
from app.services.meeting_request import parse_meeting_request
from app.services.meeting_time import MeetingTimeError, resolve_meeting_start

IST = ZoneInfo("Asia/Kolkata")
EVENTS_URL = "https://www.googleapis.com/calendar/v3/calendars/primary/events"


# ---------------------------------------------------------------------------
# Hindi-script commands (what Android speech-to-text produces)
# ---------------------------------------------------------------------------


def test_romanize_maps_command_words_and_digits_only() -> None:
    assert romanize_command("कल सुबह ६ बजे का अलार्म लगा दो") == "kal subah 6 baje ka alarm laga do"
    # Words that are not commands (names, topics) are left as said.
    assert romanize_command("राहुल के साथ मीटिंग") == "राहुल ke saath meeting"
    assert romanize_command("set an alarm") == "set an alarm"


@pytest.mark.parametrize(
    "spoken, hour",
    [
        ("कल सुबह 8 बजे का अलार्म सेट कर दो", 8),
        ("मुझे कल सुबह 6 बजे उठा देना", 6),
        ("शाम 7 बजे का अलार्म लगा दो", 19),
    ],
)
def test_hindi_script_alarm_is_set(spoken: str, hour: int) -> None:
    command = parse_device_command(spoken)
    assert command is not None and command.kind == "set_alarm"
    assert command.parameters == {"hour": hour, "minute": 0}


def test_hindi_script_alarm_without_am_pm_asks_instead_of_guessing() -> None:
    command = parse_device_command("ठीक है अलार्म सेट कर दो कल के लिए 8:00 का")
    assert command is not None and command.kind == "needs_detail"
    context = command.prompt_context()
    assert "Nothing has been set" in context
    assert "never tell them to set it themselves" in context


def test_saath_is_not_seven_hours() -> None:
    assert parse_duration_seconds("Rahul ke saath meeting") is None
    assert parse_duration_seconds("2h timer") == 7200


# ---------------------------------------------------------------------------
# Meeting and calendar-event requests
# ---------------------------------------------------------------------------


def test_english_meeting_request_keeps_person_topic_and_slot() -> None:
    intent = parse_meeting_request(
        "Raghvi, schedule a meeting with Rahul tomorrow at 4 PM regarding our project discussion."
    )
    assert intent is not None
    assert intent["kind"] == "meeting"
    assert intent["people"] == ["Rahul"]
    assert intent["title"] == "our project discussion"
    assert (intent["date"], intent["time"]) == ("tomorrow", "4 pm")


@pytest.mark.parametrize(
    "spoken",
    [
        "12 baje meeting set kar do",
        "kal 4 baje meeting fix kar do",
        "कल शाम 4 बजे मीटिंग शेड्यूल कर दो",
    ],
)
def test_more_ways_of_asking_for_a_meeting_are_understood(spoken: str) -> None:
    intent = CommunicationService.parse_communication_intent(spoken)
    assert intent is not None and intent["type"] == "schedule_meeting"
    assert intent["kind"] == "meeting"


def test_evening_words_set_pm_for_a_meeting() -> None:
    assert parse_meeting_request("raat 9 baje meeting rakh do")["time"] == "9:00 pm"
    assert parse_meeting_request("kal subah 9 baje meeting rakh do")["time"] == "9:00 am"


def test_hindi_name_with_meeting_is_a_person() -> None:
    intent = parse_meeting_request("कल शाम 4 बजे राहुल के साथ मीटिंग शेड्यूल कर दो")
    assert intent["people"] == ["राहुल"]
    assert intent["duration_minutes"] is None


@pytest.mark.parametrize(
    "spoken, title, minutes",
    [
        ("add study to my calendar tomorrow at 5 pm for 3 hours", "Study", 180),
        ("Aaj ke liye calendar main add krdo ki 3 ghante padhna hai", "Padhna", 180),
        ("कैलेंडर में ऐड कर दो कल शाम 5 बजे पढ़ाई", "पढ़ाई", None),
    ],
)
def test_calendar_event_request(spoken: str, title: str, minutes: int | None) -> None:
    intent = parse_meeting_request(spoken)
    assert intent is not None
    assert intent["kind"] == "event"
    assert intent["title"] == title
    assert intent["duration_minutes"] == minutes


@pytest.mark.parametrize(
    "spoken",
    ["meeting kaisi rahi aaj?", "what's on my calendar tomorrow?", "I had a meeting yesterday"],
)
def test_talking_about_meetings_is_not_a_request(spoken: str) -> None:
    assert parse_meeting_request(spoken) is None


@pytest.mark.parametrize(
    "spoken",
    ["Raghvi, send Rahul an invitation for the meeting.", "Rahul ko meeting ka invite bhej do"],
)
def test_sending_an_invite_adds_people_to_the_existing_event(spoken: str) -> None:
    command = parse_calendar_command(spoken)
    assert command is not None
    assert command.kind == "add_attendees"
    assert command.people == ["Rahul"]


def test_meeting_without_a_day_is_today_while_still_ahead() -> None:
    now = datetime(2026, 12, 20, 11, 53, tzinfo=IST)
    start = resolve_meeting_start(None, "12 baje", "Asia/Kolkata", now=now)
    assert start == datetime(2026, 12, 20, 12, 0, tzinfo=IST)
    with pytest.raises(MeetingTimeError):
        resolve_meeting_start(None, "11 am", "Asia/Kolkata", now=now)


# ---------------------------------------------------------------------------
# Answering Raghvi's question completes the request
# ---------------------------------------------------------------------------


def test_short_answer_completes_an_incomplete_alarm() -> None:
    combined = follow_up_text("alarm set kar do kal 8:00 ka", "subah")
    assert combined == "alarm set kar do kal 8:00 ka subah"
    command = parse_device_command(combined)
    assert command.kind == "set_alarm"
    assert command.parameters == {"hour": 8, "minute": 0}


def test_answer_after_a_finished_request_never_runs_it_again() -> None:
    assert follow_up_text("alarm at 6 am", "aur 7 am") is None


def test_unrelated_reply_is_not_an_answer() -> None:
    assert follow_up_text("alarm set kar do 8 baje", "accha theek hai, kya haal hai") is None
    long_reply = "subah " + "bahut lambi baat " * 6
    assert follow_up_text("alarm set kar do 8 baje", long_reply) is None


def test_calendar_event_waiting_for_a_time_takes_the_answer() -> None:
    combined = follow_up_text("calendar mein add kar do ki 3 ghante padhna hai", "shaam 5 baje")
    intent = parse_meeting_request(combined)
    assert intent["time"] == "5:00 pm"
    assert intent["duration_minutes"] == 180


async def _save_user_message(session, user, content: str, age: timedelta) -> None:
    conversation = Conversation(user_id=str(user.id), title="Conversation")
    session.add(conversation)
    await session.flush()
    session.add(
        Message(
            conversation_id=conversation.id,
            role="user",
            content=content,
            created_at=datetime.now(UTC).replace(tzinfo=None) - age,
        )
    )
    await session.commit()


async def test_command_text_uses_the_recent_previous_request(test_session, user) -> None:
    await _save_user_message(test_session, user, "alarm laga do 7 baje", timedelta(minutes=1))
    text = await command_text_for("shaam", str(user.id), test_session)
    assert text == "alarm laga do 7 baje shaam"


async def test_command_text_ignores_an_old_request(test_session, user) -> None:
    await _save_user_message(test_session, user, "alarm laga do 7 baje", timedelta(hours=2))
    assert await command_text_for("shaam", str(user.id), test_session) == "shaam"


async def test_a_full_command_is_never_merged(test_session, user) -> None:
    await _save_user_message(test_session, user, "alarm laga do 7 baje", timedelta(minutes=1))
    assert await command_text_for("timer 5 minute", str(user.id), test_session) == "timer 5 minute"


# ---------------------------------------------------------------------------
# Proposals: who is invited, how long, with or without Meet
# ---------------------------------------------------------------------------


def _intent(**overrides: Any) -> dict[str, Any]:
    base = {
        "type": "schedule_meeting",
        "kind": "meeting",
        "title": "Project sync",
        "date": "tomorrow",
        "time": "4 pm",
        "duration_minutes": None,
        "attendees": [],
        "people": [],
    }
    return base | overrides


async def test_unknown_person_gets_a_question_not_a_card(
    test_session, user, google_account
) -> None:
    context, card = await CommunicationService.propose_meeting(
        _intent(people=["Rahul"]), str(user.id), test_session, "Asia/Kolkata"
    )
    assert card is None
    assert "the email address of 'Rahul'" in context
    assert "Nothing has been scheduled" in context


async def test_person_seen_in_email_is_invited_by_that_address(
    test_session, user, google_account
) -> None:
    test_session.add(
        CommunicationItem(
            user_id=str(user.id),
            channel="email",
            sender="rahul.verma@example.com",
            sender_name="Rahul Verma",
            recipient="me@example.com",
            subject="Hi",
            body="Hello",
        )
    )
    await test_session.commit()
    _context, card = await CommunicationService.propose_meeting(
        _intent(people=["Rahul"]), str(user.id), test_session, "Asia/Kolkata"
    )
    assert card is not None
    assert card["parameters"]["attendees"] == ["rahul.verma@example.com"]


async def test_typed_address_answers_for_the_named_person(
    test_session, user, google_account
) -> None:
    _context, card = await CommunicationService.propose_meeting(
        _intent(people=["Rahul"], attendees=["rahul@example.com"]),
        str(user.id),
        test_session,
        "Asia/Kolkata",
    )
    assert card["parameters"]["attendees"] == ["rahul@example.com"]


async def test_calendar_event_has_its_length_and_no_meet_link(
    test_session, user, google_account
) -> None:
    context, card = await CommunicationService.propose_meeting(
        _intent(kind="event", title="Study", duration_minutes=180),
        str(user.id),
        test_session,
        "Asia/Kolkata",
    )
    params = card["parameters"]
    assert params["conference"] is False
    assert params["duration_minutes"] == 180
    assert "3 hours" in params["when"]
    assert "Meet" not in card["description"]
    assert "AWAITING CONFIRMATION" in context


async def test_missing_time_asks_for_it(test_session, user, google_account) -> None:
    context, card = await CommunicationService.propose_meeting(
        _intent(date="aaj", time=None), str(user.id), test_session, "Asia/Kolkata"
    )
    assert card is None
    assert "time is missing" in context


# ---------------------------------------------------------------------------
# Execution: idempotent, honest
# ---------------------------------------------------------------------------


class _Resp:
    def __init__(self, status: int, payload: Any) -> None:
        self.status = status
        self._payload = payload

    async def json(self) -> Any:
        return self._payload

    async def text(self) -> str:
        return json.dumps(self._payload)

    async def __aenter__(self) -> "_Resp":
        return self

    async def __aexit__(self, *exc: object) -> bool:
        return False


class _Google:
    """aiohttp.ClientSession stand-in that remembers events by id, as Google does."""

    def __init__(self, fail: Exception | None = None) -> None:
        self.events: dict[str, dict] = {}
        self.posts: list[dict] = []
        self.fail = fail

    def __call__(self) -> "_Google":
        return self

    async def __aenter__(self) -> "_Google":
        return self

    async def __aexit__(self, *exc: object) -> bool:
        return False

    def post(self, url: str, headers: Any = None, json: Any = None) -> _Resp:
        if self.fail:
            raise self.fail
        self.posts.append(json)
        if json.get("id") in self.events:
            return _Resp(409, {"error": {"code": 409, "message": "duplicate"}})
        event = {
            "id": json.get("id"),
            "htmlLink": "https://calendar.google.com/event?eid=1",
            "attendees": json.get("attendees", []),
        }
        if "conferenceData" in json:
            event["hangoutLink"] = "https://meet.google.com/abc-defg-hij"
        self.events[json.get("id")] = event
        return _Resp(200, event)

    def get(self, url: str, headers: Any = None) -> _Resp:
        event_id = url.rsplit("/", 1)[-1]
        if event_id in self.events:
            return _Resp(200, self.events[event_id])
        return _Resp(404, {})


@pytest.fixture
async def google_account(test_session, user) -> ConnectedAccount:
    account = ConnectedAccount(
        user_id=str(user.id),
        account_type="email",
        provider="gmail",
        account_label="Personal Gmail",
        identifier="me@example.com",
        encrypted_credentials=ConnectedAccountService.encrypt_credentials(
            str(user.id), {"auth_type": "oauth2", "refresh_token": "refresh"}
        ),
    )
    test_session.add(account)
    await test_session.commit()
    return account


def _start_at() -> str:
    start = (datetime.now(IST) + timedelta(days=2)).replace(hour=16, minute=0, second=0)
    return start.replace(microsecond=0).isoformat()


async def _invite(test_session, user, google: _Google, **kwargs: Any) -> dict[str, Any]:
    with (
        patch.object(aiohttp, "ClientSession", google),
        patch(
            "app.services.google_oauth_service.GoogleOAuthService.refresh_access_token",
            AsyncMock(return_value="access-token"),
        ),
        patch.object(CommunicationService, "send_real_email_via_smtp", return_value=True) as smtp,
    ):
        result = await CommunicationService.send_meeting_invitations(
            user_id=str(user.id),
            title="Project sync",
            date=None,
            start_time=None,
            attendees=kwargs.pop("attendees", ["rahul@example.com"]),
            session=test_session,
            start_at=_start_at(),
            timezone="Asia/Kolkata",
            **kwargs,
        )
        result["_smtp_calls"] = smtp.call_count
        return result


def test_google_event_id_uses_only_allowed_characters() -> None:
    event_id = google_event_id("0b7c3f9e-1d2a-4c5b-9e8f-7a6b5c4d3e2f")
    assert 5 <= len(event_id) <= 1024
    assert all(c in "abcdefghijklmnopqrstuv0123456789" for c in event_id)


async def test_running_the_same_proposal_twice_makes_one_event(
    test_session, user, google_account
) -> None:
    google = _Google()
    first = await _invite(test_session, user, google, event_key="p-1")
    second = await _invite(test_session, user, google, event_key="p-1")

    assert len(google.events) == 1
    assert first["calendar_created"] and second["calendar_created"]
    assert second["meet_link"] == first["meet_link"] == "https://meet.google.com/abc-defg-hij"
    assert second["_smtp_calls"] == 0


async def test_event_length_and_no_meet_for_plain_events(
    test_session, user, google_account
) -> None:
    google = _Google()
    result = await _invite(
        test_session, user, google, attendees=[], duration_minutes=180, conference=False
    )
    payload = google.posts[0]
    start = datetime.fromisoformat(payload["start"]["dateTime"])
    end = datetime.fromisoformat(payload["end"]["dateTime"])
    assert end - start == timedelta(hours=3)
    assert "conferenceData" not in payload
    assert result["calendar_created"] and result["meet_link"] is None


async def test_lost_connection_never_sends_a_second_invite(
    test_session, user, google_account
) -> None:
    google = _Google(fail=aiohttp.ClientConnectionError("connection reset"))
    result = await _invite(test_session, user, google, event_key="p-2")

    assert result["calendar_created"] is False
    assert result["calendar_outcome_unknown"] is True
    assert result["_smtp_calls"] == 0  # no fallback email that could double-invite
    assert result["sent_to"] == []


async def _proposal(test_session, user) -> ActionProposal:
    proposal = ActionProposal(
        user_id=str(user.id),
        action_type="schedule_meeting",
        parameters={
            "title": "Project sync",
            "start_at": _start_at(),
            "timezone": "Asia/Kolkata",
            "attendees": ["rahul@example.com"],
            "duration_minutes": 30,
            "conference": True,
        },
        description="Schedule 'Project sync'",
        status="awaiting_confirmation",
    )
    test_session.add(proposal)
    await test_session.commit()
    return proposal


async def test_confirm_passes_length_meet_choice_and_fixed_event_id(test_session, user) -> None:
    proposal = await _proposal(test_session, user)
    send = AsyncMock(return_value={"calendar_created": True, "sent_to": ["rahul@example.com"]})
    with patch.object(CommunicationService, "send_meeting_invitations", send):
        done = await ActionService.confirm_action(
            str(user.id), str(proposal.id), True, test_session
        )
    assert done.status == "executed"
    kwargs = send.await_args.kwargs
    assert kwargs["duration_minutes"] == 30
    assert kwargs["conference"] is True
    assert kwargs["event_key"] == str(proposal.id)


async def test_second_confirm_is_refused_and_runs_nothing(test_session, user) -> None:
    proposal = await _proposal(test_session, user)
    send = AsyncMock(return_value={"calendar_created": True, "sent_to": ["rahul@example.com"]})
    with patch.object(CommunicationService, "send_meeting_invitations", send):
        await ActionService.confirm_action(str(user.id), str(proposal.id), True, test_session)
        with pytest.raises(HTTPException):
            await ActionService.confirm_action(str(user.id), str(proposal.id), True, test_session)
    assert send.await_count == 1


async def test_claim_already_taken_is_a_conflict(test_session, user) -> None:
    """A concurrent request claimed the proposal between our read and our claim."""
    proposal = await _proposal(test_session, user)
    send = AsyncMock()
    original_get = ActionService.get_proposal

    async def stale_read(user_id: str, proposal_id: str, session: Any) -> ActionProposal:
        loaded = await original_get(user_id, proposal_id, session)
        # Another request wins the claim right after this one read the proposal.
        await session.execute(
            ActionProposal.__table__.update()
            .where(ActionProposal.id == loaded.id)
            .values(status="confirmed")
        )
        await session.commit()
        loaded.status = "awaiting_confirmation"  # what this request saw
        return loaded

    with (
        patch.object(ActionService, "get_proposal", stale_read),
        patch.object(CommunicationService, "send_meeting_invitations", send),
        pytest.raises(HTTPException) as err,
    ):
        await ActionService.confirm_action(str(user.id), str(proposal.id), True, test_session)
    assert err.value.status_code == 409
    send.assert_not_awaited()


async def test_unknown_outcome_is_reported_as_failed_not_done(test_session, user) -> None:
    proposal = await _proposal(test_session, user)
    send = AsyncMock(
        return_value={
            "calendar_created": False,
            "calendar_outcome_unknown": True,
            "sent_to": [],
            "error": "Couldn't reach Google Calendar, so it's unclear whether the event was made",
        }
    )
    with patch.object(CommunicationService, "send_meeting_invitations", send):
        done = await ActionService.confirm_action(
            str(user.id), str(proposal.id), True, test_session
        )
    assert done.status == "failed"
    assert done.parameters["outcome_unknown"] is True
    message = CommunicationService.describe_meeting_outcome(done.status, done.parameters)
    assert message.startswith("I couldn't schedule")


# ---------------------------------------------------------------------------
# What the user sees and what the persona is told
# ---------------------------------------------------------------------------


def test_reply_cut_off_before_closing_tags_shows_no_tags() -> None:
    raw = (
        "<emotion>playful</emotion>\n<voice_text>Arre suno toh... calendar mein event add "
        "karne ka kaam"
    )
    parts = split_persona_reply(raw)
    assert "<" not in parts.display and "<" not in parts.spoken
    assert parts.display.startswith("Arre suno toh")
    assert parts.emotion == "playful"


def test_complete_reply_is_split_into_its_parts() -> None:
    parts = split_persona_reply(
        "<emotion>warm</emotion><voice_text>नमस्ते!</voice_text><chat_text>Hello!</chat_text>"
    )
    assert (parts.spoken, parts.display, parts.emotion) == ("नमस्ते!", "Hello!", "warm")


def test_untagged_reply_and_hidden_reasoning() -> None:
    assert split_persona_reply("Just text").display == "Just text"
    assert strip_tags("<thought>plan</thought>Hi <chat_text>there") == "Hi there"


async def test_persona_never_told_to_claim_or_refuse_actions(test_session) -> None:
    prompt = await build_system_prompt(user_memories=[], session=test_session)
    assert "Schedule the meeting with requested date, time, and invited participants" not in prompt
    assert "you cannot set, change or" not in prompt
    assert "Never tell them to set it themselves" in prompt
    assert 'never say "done"' in prompt
    assert "Never mention them, their names" in prompt


# ---------------------------------------------------------------------------
# Raghvi keeps asking until she has everything
# ---------------------------------------------------------------------------


def test_answers_over_several_turns_build_one_request() -> None:
    from app.services.command_text import pending_request_text

    first = pending_request_text(["meeting rakh do Rahul ke saath"], "kal 4 baje")
    assert first == "meeting rakh do Rahul ke saath kal 4 baje"
    # Rahul's address is still missing, so the next answer joins the same request.
    second = pending_request_text(
        ["kal 4 baje", "meeting rakh do Rahul ke saath"], "rahul@example.com"
    )
    intent = parse_meeting_request(second)
    assert (intent["date"], intent["time"]) == ("kal", "4 baje")
    assert intent["attendees"] == ["rahul@example.com"]


def test_alarm_details_collected_over_two_answers() -> None:
    from app.services.command_text import pending_request_text

    combined = pending_request_text(["8 baje", "alarm laga do"], "subah")
    assert parse_device_command(combined).parameters == {"hour": 8, "minute": 0}


def test_reschedule_answer_is_the_new_time() -> None:
    from app.services.command_text import pending_request_text

    combined = pending_request_text(["reschedule my call with Rahul"], "5 pm")
    command = parse_calendar_command(combined)
    assert command.kind == "reschedule" and command.new_time == "5 pm"


def test_completed_request_is_not_extended() -> None:
    from app.services.command_text import pending_request_text

    done = "meeting rakh do Rahul ke saath rahul@x.com kal 4 baje"
    assert pending_request_text(["kal 4 baje", done], "5 baje") is None


def test_changing_the_subject_drops_the_unfinished_request() -> None:
    from app.services.command_text import pending_request_text

    assert pending_request_text(["kya haal hai yaar", "alarm laga do"], "subah") is None


async def test_answers_are_read_from_the_conversation(test_session, user) -> None:
    conversation = Conversation(user_id=str(user.id), title="Conversation")
    test_session.add(conversation)
    await test_session.flush()
    now = datetime.now(UTC).replace(tzinfo=None)
    for minutes_ago, text in ((3, "meeting rakh do Rahul ke saath"), (1, "kal 4 baje")):
        test_session.add(
            Message(
                conversation_id=conversation.id,
                role="user",
                content=text,
                created_at=now - timedelta(minutes=minutes_ago),
            )
        )
    await test_session.commit()
    text = await command_text_for("sirf mere liye", str(user.id), test_session)
    assert text == "meeting rakh do Rahul ke saath kal 4 baje sirf mere liye"


async def test_just_me_skips_the_invite_and_makes_the_card(
    test_session, user, google_account
) -> None:
    intent = parse_meeting_request("meeting rakh do Rahul ke saath kal 4 baje sirf mere liye")
    assert intent["no_invite"] is True
    _context, card = await CommunicationService.propose_meeting(
        intent, str(user.id), test_session, "Asia/Kolkata"
    )
    assert card is not None
    assert card["parameters"]["attendees"] == []


async def test_everything_missing_is_asked_in_one_go(test_session, user, google_account) -> None:
    context, card = await CommunicationService.propose_meeting(
        _intent(date=None, time=None, people=["Rahul"]), str(user.id), test_session, "Asia/Kolkata"
    )
    assert card is None
    assert "day and time are missing" in context
    assert "the email address of 'Rahul'" in context
    assert "Ask for ALL of these together" in context
    assert "keep asking until you have everything" in context


async def test_without_google_raghvi_says_connect_instead_of_a_card(test_session, user) -> None:
    context, card = await CommunicationService.propose_meeting(
        _intent(kind="event", title="Study"), str(user.id), test_session, "Asia/Kolkata"
    )
    assert card is None
    assert "[CALENDAR: NOT CONNECTED]" in context
    assert "Settings → Connected accounts" in context
    assert "The user asked for: 'Study' tomorrow 4 pm" in context
    assert "Nothing has been done" in context


async def test_meeting_without_google_asks_to_connect_first(test_session, user) -> None:
    """Even with invitees, nothing is collected or proposed until Google is connected."""
    context, card = await CommunicationService.propose_meeting(
        _intent(time=None, attendees=["rahul@example.com"]),
        str(user.id),
        test_session,
        "Asia/Kolkata",
    )
    assert card is None
    assert "[CALENDAR: NOT CONNECTED]" in context
    assert "do not ask for other details" in context


async def test_email_questions_without_an_account_say_connect(
    client, auth_headers, monkeypatch
) -> None:
    import app.services.ai.providers.gemini as gemini_module

    seen: dict[str, str] = {}

    class _Gemini:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def send_message(self, messages, system_prompt, max_tokens=800, temperature=0.7):
            seen["prompt"] = system_prompt
            return "<voice_text>ok</voice_text><chat_text>ok</chat_text>", 1

    monkeypatch.setattr(gemini_module, "GeminiAdapter", _Gemini)
    resp = await client.post(
        "/chat/live-gemini-voice",
        json={"message": "check my unread emails"},
        headers=auth_headers,
    )
    assert resp.status_code == 200, resp.text
    assert "[EMAIL: NOT CONNECTED]" in seen["prompt"]
    assert "No new or unread emails found" not in seen["prompt"]


async def test_failed_lookup_is_reported_not_guessed(test_session, user, monkeypatch) -> None:
    from app.services.turn_requests import carry_out, understand_turn

    await_has_account = AsyncMock(return_value=True)
    monkeypatch.setattr("app.services.account_status.has_email_account", await_has_account)
    monkeypatch.setattr(
        CommunicationService, "get_emails", AsyncMock(side_effect=RuntimeError("db down"))
    )
    turn = await understand_turn("check my emails", str(user.id), test_session, "UTC")
    outcome = await carry_out(turn, "check my emails", str(user.id), test_session, "UTC")
    assert outcome.action is None
    assert "LOOKUP FAILED" in outcome.context


def test_plain_event_does_not_ask_for_invitees() -> None:
    proposal = ActionProposal(
        action_type="schedule_meeting",
        description="Add 'Study' to your calendar.",
        parameters={"attendees": [], "conference": False},
    )
    context = CommunicationService.meeting_awaiting_confirmation_context(proposal)
    assert "email address" not in context
