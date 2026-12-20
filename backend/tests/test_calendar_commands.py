"""Calendar changes: Raghvi finds the one event the user means in Google Calendar, never
guesses an event or an email address, and reports a change only when Google made it
(Module 1)."""

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import AsyncClient

from app.core.config import get_settings
from app.services import calendar_service as cal
from app.services.calendar_commands import (
    CalendarCommand,
    EventTarget,
    _new_start,
    describe_calendar_outcome,
    match_events,
    parse_calendar_command,
    resolve_calendar_command,
)
from app.services.meeting_time import MeetingTimeError, get_timezone

TZ = get_settings().meeting_timezone


def cmd(text: str) -> CalendarCommand:
    result = parse_calendar_command(text)
    assert result is not None, f"not recognised: {text!r}"
    return result


def at(days: int, hour: int, minute: int = 0) -> datetime:
    day = datetime.now(get_timezone(TZ)).date() + timedelta(days=days)
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=get_timezone(TZ))


def event(eid: str, title: str, start: datetime, attendees=(), minutes: int = 60):
    return cal.CalendarEvent(
        id=eid,
        title=title,
        start=start,
        end=start + timedelta(minutes=minutes),
        attendees=list(attendees),
    )


# --- parsing ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "day", "days"),
    [
        ("what's on my calendar today", "today", 1),
        ("do I have any meetings tomorrow", "tomorrow", 1),
        ("what's my schedule tomorrow", "tomorrow", 1),
        ("aaj meri kya meetings hain", "aaj", 1),
        ("show my calendar for this week", None, 7),
    ],
)
def test_view_requests(text, day, days):
    c = cmd(text)
    assert (c.kind, c.view_date, c.view_days) == ("view", day, days)


@pytest.mark.parametrize(
    ("text", "target", "new_date", "new_time", "shift"),
    [
        (
            "move my 3pm meeting with Rahul to 5pm",
            {"time": "3pm", "people": ["rahul"]},
            None,
            "5pm",
            None,
        ),
        (
            "reschedule tomorrow's design review to friday 4pm",
            {"date": "tomorrow", "keywords": ["design", "review"]},
            "friday",
            "4pm",
            None,
        ),
        ("move my meeting with Rahul to tomorrow", {"people": ["rahul"]}, "tomorrow", None, None),
        ("postpone the standup by 30 minutes", {}, None, None, 30),
        ("prepone the call with Priya by half an hour", {"people": ["priya"]}, None, None, -30),
        ("push my next meeting back by an hour", {"next_one": True}, None, None, 60),
        ("Rahul wali meeting ko 5 baje kar do", {"people": ["rahul"]}, None, "5 baje", None),
        ("meeting ka time 6 baje kar do", {}, None, "6 baje", None),
        ("meeting ko kal tak postpone karo", {}, "kal", None, None),
        ("reschedule my meeting with Rahul", {"people": ["rahul"]}, None, None, None),
    ],
)
def test_reschedule_requests(text, target, new_date, new_time, shift):
    c = cmd(text)
    assert c.kind == "reschedule"
    for key, value in target.items():
        assert getattr(c.target, key) == value, key
    assert (c.new_date, c.new_time, c.shift_minutes) == (new_date, new_time, shift)


@pytest.mark.parametrize(
    ("text", "time", "date", "people"),
    [
        ("cancel my 4pm meeting", "4pm", None, []),
        ("cancel tomorrow's call with Amit", None, "tomorrow", ["amit"]),
        ("meeting cancel kar do", None, None, []),
    ],
)
def test_cancel_requests(text, time, date, people):
    c = cmd(text)
    assert c.kind == "cancel"
    assert (c.target.time, c.target.date, c.target.people) == (time, date, people)
    assert c.target.keywords == []


@pytest.mark.parametrize(
    ("text", "kind", "people", "keywords", "time"),
    [
        (
            "add priya@example.com to the design review meeting",
            "add_attendees",
            ["priya@example.com"],
            ["design", "review"],
            None,
        ),
        ("invite Rahul and Amit to my 3pm call", "add_attendees", ["Rahul", "Amit"], [], "3pm"),
        ("Rahul ko meeting mein add karo", "add_attendees", ["Rahul"], [], None),
        ("remove Amit from the budget meeting", "remove_attendees", ["Amit"], ["budget"], None),
        ("Amit ko meeting se hata do", "remove_attendees", ["Amit"], [], None),
    ],
)
def test_attendee_requests(text, kind, people, keywords, time):
    c = cmd(text)
    assert (c.kind, c.people, c.target.keywords, c.target.time) == (kind, people, keywords, time)


@pytest.mark.parametrize(
    "text",
    [
        # creating a meeting belongs to the meeting flow
        "schedule a meeting with rahul@x.com tomorrow at 4pm",
        "book a meeting tomorrow 3pm",
        "kal 4 baje meeting rakh do",
        "set up a call with Amit on friday at 5pm",
        # other handlers
        "set an alarm for my meeting at 7am",
        "cancel my alarm",
        "what did Rahul say on whatsapp",
        "remind me to cancel the meeting",
        "remember that my meetings are on mondays",
        # not about the calendar
        "I had a great meeting today",
        "I need to change for the meeting",
        "move the sofa to the left",
        "change my name",
    ],
)
def test_not_calendar_changes(text):
    assert parse_calendar_command(text) is None


# --- finding the event -----------------------------------------------------------------

EVENTS = [
    event("a", "Design Review", at(1, 15), ["rahul.sharma@example.com"]),
    event("b", "Budget sync", at(1, 17), ["amit@example.com"]),
    event("c", "1:1 with Priya", at(2, 15), ["priya@example.com"]),
]


@pytest.mark.parametrize(
    ("target", "ids"),
    [
        (EventTarget(time="3pm"), ["a", "c"]),  # two 3pm events: ask, never pick one
        (EventTarget(time="3pm", people=["rahul"]), ["a"]),
        (EventTarget(people=["priya"]), ["c"]),
        (EventTarget(keywords=["budget"]), ["b"]),
        (EventTarget(keywords=["design", "review"]), ["a"]),
        (EventTarget(next_one=True), ["a"]),
        (EventTarget(people=["nobody"]), []),
    ],
)
def test_match_events(target, ids):
    assert [e.id for e in match_events(EVENTS, target, TZ)] == ids


def test_new_start_keeps_the_day_or_the_time_the_user_did_not_change():
    ev = event("a", "Design Review", at(1, 15))
    assert _new_start(CalendarCommand("reschedule", new_time="5pm"), ev, TZ) == at(1, 17)
    moved = _new_start(CalendarCommand("reschedule", shift_minutes=-30), ev, TZ)
    assert moved == at(1, 14, 30)
    with pytest.raises(MeetingTimeError):
        _new_start(CalendarCommand("reschedule"), ev, TZ)  # no new time: ask
    with pytest.raises(MeetingTimeError):
        _new_start(CalendarCommand("reschedule", new_time="3pm"), ev, TZ)  # same slot
    past = event("p", "Done", datetime.now(get_timezone(TZ)) + timedelta(minutes=10))
    with pytest.raises(MeetingTimeError):
        _new_start(CalendarCommand("reschedule", shift_minutes=-60), past, TZ)


# --- resolving against Google Calendar -------------------------------------------------


def _google(events=EVENTS, token="tok"):
    return (
        patch.object(cal, "google_access", AsyncMock(return_value=(MagicMock(), token))),
        patch.object(cal, "list_upcoming", AsyncMock(return_value=list(events))),
    )


async def _resolve(text, user, session, events=EVENTS, token="tok"):
    access, listing = _google(events, token)
    with access, listing:
        return await resolve_calendar_command(cmd(text), user.id, session)


async def test_no_google_account_says_so(user, test_session):
    context, proposal = await _resolve("cancel my 4pm meeting", user, test_session, token=None)
    assert context.startswith("[CALENDAR: NOT CONNECTED]")
    assert proposal is None


async def test_one_matching_event_becomes_a_proposal_to_confirm(user, test_session):
    context, proposal = await _resolve("move my 3pm meeting with Rahul to 5pm", user, test_session)
    assert "AWAITING CONFIRMATION" in context
    assert proposal["action_type"] == "reschedule_meeting"
    params = proposal["parameters"]
    assert params["event_id"] == "a"
    assert datetime.fromisoformat(params["new_start_at"]) == at(1, 17)
    assert params["timezone"] == TZ
    assert "Design Review" in proposal["description"]


async def test_ambiguous_or_missing_event_asks(user, test_session):
    context, proposal = await _resolve("cancel my 3pm meeting", user, test_session)
    assert context.startswith("[CALENDAR: NEEDS DETAIL] Several events match")
    assert "Design Review" in context and "1:1 with Priya" in context
    assert proposal is None

    context, proposal = await _resolve("cancel my meeting with Zoya", user, test_session)
    assert "No calendar event matches" in context
    assert proposal is None


async def test_missing_new_time_asks(user, test_session):
    context, proposal = await _resolve("reschedule my meeting with Rahul", user, test_session)
    assert "NEEDS DETAIL" in context and "What time" in context
    assert proposal is None


async def test_calendar_errors_are_reported_not_hidden(user, test_session):
    access = patch.object(cal, "google_access", AsyncMock(return_value=(MagicMock(), "tok")))
    failing = patch.object(
        cal,
        "list_upcoming",
        AsyncMock(side_effect=cal.CalendarError("refused", needs_reauth=True)),
    )
    with access, failing:
        context, proposal = await resolve_calendar_command(
            cmd("cancel my 4pm meeting"), user.id, test_session
        )
    assert context.startswith("[CALENDAR: LOOKUP FAILED]") and "reconnect" in context
    assert proposal is None


async def test_view_lists_only_real_events(user, test_session):
    context, _ = await _resolve("what's on my calendar tomorrow", user, test_session)
    assert "Design Review" in context and "Budget sync" in context
    context, _ = await _resolve("what's on my calendar today", user, test_session, events=[])
    assert context.startswith("[CALENDAR: NO EVENTS]")


async def _seed_email(session, user_id, name, sender):
    from app.models.communication import CommunicationItem

    session.add(
        CommunicationItem(
            user_id=str(user_id),
            channel="email",
            sender=sender,
            sender_name=name,
            recipient="me@example.com",
            body="hi",
        )
    )
    await session.commit()


async def test_invite_by_name_uses_an_email_actually_seen(user, test_session):
    await _seed_email(test_session, user.id, "Neha Gupta", "Neha Gupta <neha.g@example.com>")
    context, proposal = await _resolve("invite Neha to the budget meeting", user, test_session)
    assert proposal["action_type"] == "update_meeting_attendees"
    assert proposal["parameters"]["add"] == ["neha.g@example.com"]
    assert proposal["parameters"]["event_id"] == "b"


async def test_unknown_or_ambiguous_name_asks_for_the_email(user, test_session):
    context, proposal = await _resolve("invite Kabir to the budget meeting", user, test_session)
    assert "No email address is known" in context and proposal is None

    await _seed_email(test_session, user.id, "Neha Gupta", "neha.g@example.com")
    await _seed_email(test_session, user.id, "Neha Rao", "neha.rao@example.com")
    context, proposal = await _resolve("invite Neha to the budget meeting", user, test_session)
    assert "could be" in context and proposal is None


async def test_remove_by_name_matches_the_events_own_attendees(user, test_session):
    context, proposal = await _resolve(
        "remove Rahul from the design review meeting", user, test_session
    )
    assert proposal["parameters"]["remove"] == ["rahul.sharma@example.com"]


# --- executing on confirmation ---------------------------------------------------------


async def _propose(session, user, action_type, params):
    from app.services.action_service import ActionService

    return await ActionService.propose_action(user.id, action_type, params, "change", session)


async def _confirm(session, user, proposal):
    from app.services.action_service import ActionService

    return await ActionService.confirm_action(user.id, str(proposal.id), True, session)


async def test_confirmed_reschedule_executes_only_when_google_applies_it(user, test_session):
    new_start = at(2, 11)
    proposal = await _propose(
        test_session,
        user,
        "reschedule_meeting",
        {"event_id": "a", "title": "Design Review", "new_start_at": new_start.isoformat()},
    )
    access = patch.object(cal, "google_access", AsyncMock(return_value=(MagicMock(), "tok")))
    moved = event("a", "Design Review", new_start)
    with access, patch.object(cal, "reschedule", AsyncMock(return_value=moved)) as resched:
        result = await _confirm(test_session, user, proposal)
    assert result.status == "executed"
    assert resched.await_args.args[2] == new_start
    assert "now starts" in describe_calendar_outcome(
        result.action_type, result.status, result.parameters
    )


async def test_confirmed_change_that_google_refuses_is_failed(user, test_session):
    proposal = await _propose(
        test_session, user, "cancel_meeting", {"event_id": "a", "title": "Design Review"}
    )
    access = patch.object(cal, "google_access", AsyncMock(return_value=(MagicMock(), "tok")))
    refused = AsyncMock(side_effect=cal.CalendarError("access refused", needs_reauth=True))
    with access, patch.object(cal, "cancel", refused):
        result = await _confirm(test_session, user, proposal)
    assert result.status == "failed"
    assert result.parameters["requires_calendar_reauth"] is True
    text = describe_calendar_outcome(result.action_type, result.status, result.parameters)
    assert text.startswith("I couldn't change 'Design Review'") and "Reconnect" in text


async def test_confirmed_change_without_google_account_fails(user, test_session):
    proposal = await _propose(test_session, user, "cancel_meeting", {"event_id": "a"})
    with patch.object(cal, "google_access", AsyncMock(return_value=(None, None))):
        result = await _confirm(test_session, user, proposal)
    assert result.status == "failed"
    assert "No Google account" in result.parameters["error"]


async def test_confirmed_attendee_change_reports_what_changed(user, test_session):
    proposal = await _propose(
        test_session,
        user,
        "update_meeting_attendees",
        {"event_id": "b", "title": "Budget sync", "add": ["a@example.com", "b@example.com"]},
    )
    access = patch.object(cal, "google_access", AsyncMock(return_value=(MagicMock(), "tok")))
    done = AsyncMock(return_value=(EVENTS[1], ["a@example.com"], []))
    with access, patch.object(cal, "change_attendees", done):
        result = await _confirm(test_session, user, proposal)
    assert result.status == "executed"
    assert result.parameters["unchanged"] == ["b@example.com"]  # already invited
    text = describe_calendar_outcome(result.action_type, result.status, result.parameters)
    assert "Invited a@example.com" in text and "No change needed for b@example.com" in text


@pytest.mark.parametrize(
    ("action_type", "params"),
    [
        ("cancel_meeting", {}),
        ("reschedule_meeting", {"event_id": "a", "new_start_at": "2099-01-01T10:00:00"}),
        ("reschedule_meeting", {"event_id": "a", "new_start_at": "soon"}),
        ("update_meeting_attendees", {"event_id": "a", "add": []}),
        ("update_meeting_attendees", {"event_id": "a", "add": ["Rahul"]}),
    ],
)
def test_invalid_calendar_proposals_are_rejected(action_type, params):
    from app.services.action_service import ActionService

    with pytest.raises(ValueError):
        ActionService.validate_action_params(action_type, params)


# --- the Google Calendar client --------------------------------------------------------


def _google_event(eid, start, attendees=()):
    return {
        "id": eid,
        "summary": "Sync",
        "start": {"dateTime": start.isoformat()},
        "end": {"dateTime": (start + timedelta(hours=1)).isoformat()},
        "attendees": [{"email": a} for a in attendees],
    }


def test_all_day_events_are_skipped():
    assert cal.CalendarEvent.from_google({"id": "x", "start": {"date": "2099-01-01"}}) is None


async def test_reschedule_keeps_the_length_and_checks_googles_reply():
    start = at(3, 10)
    current = _google_event("e", at(1, 9))
    current["end"]["dateTime"] = (at(1, 9) + timedelta(minutes=30)).isoformat()
    calls = []

    async def fake(method, url, token, json=None):
        calls.append((method, json))
        if method == "GET":
            return current
        return _google_event("e", datetime.fromisoformat(json["start"]["dateTime"]))

    with patch.object(cal, "_request", fake):
        updated = await cal.reschedule("tok", "e", start, TZ)
    assert updated.start == start
    sent = calls[1][1]
    assert datetime.fromisoformat(sent["end"]["dateTime"]) == start + timedelta(minutes=30)

    async def ignores(method, url, token, json=None):
        return current  # Google answered without the new time

    with patch.object(cal, "_request", ignores), pytest.raises(cal.CalendarError):
        await cal.reschedule("tok", "e", start, TZ)


async def test_change_attendees_fails_when_google_drops_the_change():
    raw = _google_event("e", at(1, 9), ["old@example.com"])

    async def drops(method, url, token, json=None):
        return raw  # the PATCH reply still has only the old attendee

    with patch.object(cal, "_request", drops), pytest.raises(cal.CalendarError):
        await cal.change_attendees("tok", "e", ["new@example.com"], [])

    async def applies(method, url, token, json=None):
        if method == "GET":
            return raw
        return _google_event("e", at(1, 9), [a["email"] for a in json["attendees"]])

    with patch.object(cal, "_request", applies):
        _ev, added, removed = await cal.change_attendees(
            "tok", "e", ["new@example.com", "old@example.com"], []
        )
    assert (added, removed) == (["new@example.com"], [])


def test_user_timezone_prefers_a_valid_phone_setting():
    assert (
        cal.user_timezone(MagicMock(preferences={"timezone": "Europe/Berlin"})) == "Europe/Berlin"
    )
    assert cal.user_timezone(MagicMock(preferences={"timezone": "Mars/Base"})) == TZ
    assert cal.user_timezone(None) == TZ


# --- through /chat/send ----------------------------------------------------------------


def _mock_ai():
    ai = MagicMock()
    ai.send_message = AsyncMock(
        return_value=("<chat_text>Here is what I found.</chat_text>", 5, "mock_ai")
    )
    return ai


async def test_chat_send_returns_the_calendar_change_card(client: AsyncClient, auth_headers):
    ai = _mock_ai()
    access, listing = _google()
    with patch("app.services.chat.get_ai_client", return_value=ai), access, listing:
        resp = await client.post(
            "/chat/send",
            headers=auth_headers,
            json={"content": "reschedule my meeting with Rahul to 5pm"},
        )
    assert resp.status_code == 200, resp.text
    action = resp.json()["action_proposal"]
    assert action["action_type"] == "reschedule_meeting"
    assert action["proposal_id"]
    prompt = ai.send_message.await_args.kwargs["system_prompt"]
    assert "[CALENDAR: CHANGE AWAITING CONFIRMATION]" in prompt

    confirm = await client.post(
        f"/actions/{action['proposal_id']}/confirm",
        headers=auth_headers,
        json={"confirmed": True},
    )
    # The test has no real Google account: the change must be reported as failed.
    assert confirm.status_code == 200, confirm.text
    assert confirm.json()["status"] == "failed"
    assert confirm.json()["outcome"].startswith("I couldn't change")


async def test_chat_send_reschedule_is_not_read_as_a_new_meeting(client: AsyncClient, auth_headers):
    ai = _mock_ai()
    with (
        patch("app.services.chat.get_ai_client", return_value=ai),
        patch.object(cal, "google_access", AsyncMock(return_value=(None, None))),
    ):
        resp = await client.post(
            "/chat/send",
            headers=auth_headers,
            json={"content": "reschedule the meeting regarding budget to 2099-03-10 at 4 pm"},
        )
    assert resp.status_code == 200, resp.text
    assert resp.json()["action_proposal"] is None
    prompt = ai.send_message.await_args.kwargs["system_prompt"]
    assert "[CALENDAR: NOT CONNECTED]" in prompt
    assert "MEETING AWAITING CONFIRMATION" not in prompt


async def test_new_meetings_use_the_users_timezone(client: AsyncClient, auth_headers):
    bad = await client.patch("/auth/me", headers=auth_headers, json={"timezone": "Mars/Base"})
    assert bad.status_code == 422
    ok = await client.patch("/auth/me", headers=auth_headers, json={"timezone": "Europe/Berlin"})
    assert ok.json()["preferences"]["timezone"] == "Europe/Berlin"
    with (
        patch("app.services.chat.get_ai_client", return_value=_mock_ai()),
        patch("app.services.account_status.has_google_calendar", AsyncMock(return_value=True)),
    ):
        resp = await client.post(
            "/chat/send",
            headers=auth_headers,
            json={"content": "schedule a meeting with rahul@example.com on 2099-03-10 at 4 pm"},
        )
    params = resp.json()["action_proposal"]["parameters"]
    assert params["timezone"] == "Europe/Berlin"
    assert params["start_at"].endswith("+01:00")
    assert datetime.fromisoformat(params["start_at"]).astimezone(UTC).hour == 15
