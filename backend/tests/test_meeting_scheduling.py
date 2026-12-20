"""Meeting scheduling must book the real slot and never claim more than actually happened."""

import json
from datetime import datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

import aiohttp
import pytest

from app.models.action import ActionProposal
from app.models.connected_account import ConnectedAccount
from app.services.action_service import ActionService
from app.services.communication_service import CommunicationService
from app.services.connected_account_service import ConnectedAccountService
from app.services.meeting_time import (
    MeetingTimeError,
    resolve_meeting_date,
    resolve_meeting_start,
    resolve_meeting_time,
)

IST = ZoneInfo("Asia/Kolkata")
# A Tuesday morning in IST.
NOW = datetime(2026, 12, 15, 9, 30, tzinfo=IST)
CALENDAR_URL = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
GMAIL_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"


# ---------------------------------------------------------------------------
# Date and time resolution
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("spoken", "expected"),
    [
        ("2026-12-20", "2026-12-20"),
        ("today", "2026-12-15"),
        ("aaj", "2026-12-15"),
        ("tomorrow", "2026-12-16"),
        ("kal", "2026-12-16"),
        ("day after tomorrow", "2026-12-17"),
        ("parso", "2026-12-17"),
        ("friday", "2026-12-18"),
        # Said on a Tuesday, "Tuesday" means next week's.
        ("tuesday", "2026-12-22"),
    ],
)
def test_resolve_meeting_date(spoken: str, expected: str) -> None:
    assert resolve_meeting_date(spoken, NOW.date()).isoformat() == expected


@pytest.mark.parametrize(
    ("spoken", "expected"),
    [
        ("4 pm", "16:00"),
        ("4:30pm", "16:30"),
        ("4.30 p.m.", "16:30"),
        ("11 am", "11:00"),
        ("12 pm", "12:00"),
        ("12 am", "00:00"),
        ("16:00", "16:00"),
        ("4 baje", "16:00"),
        ("10 baje", "10:00"),
        ("12 baje", "12:00"),
    ],
)
def test_resolve_meeting_time(spoken: str, expected: str) -> None:
    assert resolve_meeting_time(spoken).strftime("%H:%M") == expected


@pytest.mark.parametrize("spoken", [None, "", "4", "10:30", "25:00", "13 pm", "4:75 pm", "soon"])
def test_unresolvable_time_raises_instead_of_guessing(spoken: str | None) -> None:
    with pytest.raises(MeetingTimeError):
        resolve_meeting_time(spoken)


@pytest.mark.parametrize("spoken", [None, "", "someday", "2026-13-45"])
def test_unresolvable_date_raises_instead_of_guessing(spoken: str | None) -> None:
    with pytest.raises(MeetingTimeError):
        resolve_meeting_date(spoken, NOW.date())


def test_resolve_meeting_start_is_timezone_aware() -> None:
    start = resolve_meeting_start("tomorrow", "4 pm", "Asia/Kolkata", now=NOW)
    assert start == datetime(2026, 12, 16, 16, 0, tzinfo=IST)
    assert start.isoformat() == "2026-12-16T16:00:00+05:30"


def test_meeting_in_the_past_is_rejected() -> None:
    with pytest.raises(MeetingTimeError, match="already passed"):
        resolve_meeting_start("today", "9 am", "Asia/Kolkata", now=NOW)


def test_unknown_timezone_is_rejected() -> None:
    with pytest.raises(MeetingTimeError, match="timezone"):
        resolve_meeting_start("tomorrow", "4 pm", "Mars/Olympus", now=NOW)


# ---------------------------------------------------------------------------
# Intent parsing
# ---------------------------------------------------------------------------


def test_intent_keeps_date_time_and_topic() -> None:
    intent = CommunicationService.parse_communication_intent(
        "Raghvi, schedule a meeting with rahul@example.com tomorrow at 4 PM "
        "regarding our project discussion and send him an invitation."
    )
    assert intent == {
        "type": "schedule_meeting",
        "title": "our project discussion",
        "date": "tomorrow",
        "time": "4 pm",
        "attendees": ["rahul@example.com"],
        "kind": "meeting",
        "duration_minutes": None,
        "people": [],
        "no_invite": False,
    }


def test_intent_leaves_missing_details_empty() -> None:
    intent = CommunicationService.parse_communication_intent("Schedule a meeting with the team")
    assert intent["date"] is None
    assert intent["time"] is None


def test_intent_prefers_day_after_tomorrow_and_ignores_kal_inside_words() -> None:
    intent = CommunicationService.parse_communication_intent(
        "schedule meeting day after tomorrow at 11 am"
    )
    assert intent["date"] == "day after tomorrow"

    intent = CommunicationService.parse_communication_intent(
        "schedule meeting with kalpana@example.com at 11 am"
    )
    assert intent["date"] is None


# ---------------------------------------------------------------------------
# Proposals
# ---------------------------------------------------------------------------


async def test_proposal_stores_exact_slot_and_no_meet_link(test_session, user) -> None:
    proposal = await CommunicationService.schedule_meeting_action(
        user_id=str(user.id),
        title="Project sync",
        date="tomorrow",
        start_time="4 pm",
        attendees=["rahul@example.com"],
        session=test_session,
    )

    params = proposal.parameters
    assert proposal.status == "awaiting_confirmation"
    assert "meet_link" not in params
    assert "meet.google.com" not in proposal.description
    assert params["start_at"].endswith("16:00:00+05:30")
    assert params["timezone"] == "Asia/Kolkata"
    assert "created when you confirm" in proposal.description


async def test_proposal_with_missing_time_is_refused(test_session, user) -> None:
    with pytest.raises(MeetingTimeError):
        await CommunicationService.schedule_meeting_action(
            user_id=str(user.id),
            title="Sync",
            date="tomorrow",
            start_time=None,
            attendees=[],
            session=test_session,
        )


async def test_schedule_endpoint_rejects_unresolvable_time(client, auth_headers) -> None:
    res = await client.post(
        "/communications/meetings/schedule",
        headers=auth_headers,
        json={"title": "Sync", "date": "tomorrow", "time": "4", "attendees": []},
    )
    assert res.status_code == 422
    assert "morning or the evening" in res.json()["detail"]


def test_awaiting_confirmation_context_forbids_false_claims() -> None:
    proposal = ActionProposal(
        action_type="schedule_meeting",
        description="Schedule 'Sync' on Wed 16 Dec 2026 at 4:00 PM IST with just you.",
        parameters={"attendees": []},
    )
    context = CommunicationService.meeting_awaiting_confirmation_context(proposal)
    assert "no invitation has been sent" in context
    assert "do not make up a meeting link" in context
    assert "Do not say it is done, set or scheduled" in context
    assert "they can tell you the email address" in context


# ---------------------------------------------------------------------------
# Sending invitations
# ---------------------------------------------------------------------------


class _FakeResponse:
    def __init__(self, status: int, payload: Any) -> None:
        self.status = status
        self._payload = payload

    async def json(self) -> Any:
        return self._payload

    async def text(self) -> str:
        return json.dumps(self._payload)

    async def __aenter__(self) -> "_FakeResponse":
        return self

    async def __aexit__(self, *exc: object) -> bool:
        return False


class _FakeGoogle:
    """Stands in for aiohttp.ClientSession, answering per endpoint and recording calls."""

    def __init__(self, routes: dict[str, tuple[int, Any]]) -> None:
        self.routes = routes
        self.calls: list[tuple[str, Any]] = []

    def __call__(self) -> "_FakeGoogle":
        return self

    async def __aenter__(self) -> "_FakeGoogle":
        return self

    async def __aexit__(self, *exc: object) -> bool:
        return False

    def post(self, url: str, headers: Any = None, json: Any = None) -> _FakeResponse:
        self.calls.append((url, json))
        for prefix, (status, payload) in self.routes.items():
            if url.startswith(prefix):
                return _FakeResponse(status, payload)
        raise AssertionError(f"Unexpected request to {url}")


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


def _future_start() -> str:
    return (
        (datetime.now(IST) + timedelta(days=2))
        .replace(hour=16, minute=0, second=0, microsecond=0)
        .isoformat()
    )


async def _send(test_session, user, google: _FakeGoogle, attendees: list[str]) -> dict[str, Any]:
    with (
        patch.object(aiohttp, "ClientSession", google),
        patch(
            "app.services.google_oauth_service.GoogleOAuthService.refresh_access_token",
            AsyncMock(return_value="access-token"),
        ),
        patch.object(CommunicationService, "send_real_email_via_smtp", return_value=False),
    ):
        return await CommunicationService.send_meeting_invitations(
            user_id=str(user.id),
            title="Project sync",
            date=None,
            start_time=None,
            attendees=attendees,
            session=test_session,
            start_at=_future_start(),
            timezone="Asia/Kolkata",
        )


async def test_calendar_success_uses_googles_meet_link(test_session, user, google_account) -> None:
    google = _FakeGoogle(
        {
            CALENDAR_URL: (
                200,
                {
                    "htmlLink": "https://calendar.google.com/event?eid=1",
                    "hangoutLink": "https://meet.google.com/real-link-abc",
                    "attendees": [{"email": "Rahul@Example.com"}],
                },
            )
        }
    )
    res = await _send(test_session, user, google, ["rahul@example.com", "Priya"])

    assert res["calendar_created"] is True
    assert res["meet_link"] == "https://meet.google.com/real-link-abc"
    assert res["sent_to"] == ["rahul@example.com"]
    assert res["no_email"] == ["Priya"]

    url, payload = google.calls[0]
    assert "sendUpdates=all" in url
    assert payload["start"] == {"dateTime": _future_start(), "timeZone": "Asia/Kolkata"}
    # The event description must not carry any link of our own making.
    assert "meet.google.com" not in payload["description"]


async def test_attendee_google_did_not_list_counts_as_failed(
    test_session, user, google_account
) -> None:
    google = _FakeGoogle({CALENDAR_URL: (200, {"attendees": [{"email": "a@example.com"}]})})
    res = await _send(test_session, user, google, ["a@example.com", "b@example.com"])

    assert res["sent_to"] == ["a@example.com"]
    assert res["failed_to"] == ["b@example.com"]
    assert res["meet_link"] is None


async def test_calendar_refused_falls_back_to_email_without_a_link(
    test_session, user, google_account
) -> None:
    google = _FakeGoogle(
        {
            CALENDAR_URL: (403, {"error": "insufficientPermissions"}),
            GMAIL_URL: (200, {"id": "msg-1"}),
        }
    )
    res = await _send(test_session, user, google, ["rahul@example.com"])

    assert res["calendar_created"] is False
    assert res["requires_calendar_reauth"] is True
    assert res["meet_link"] is None
    assert res["sent_to"] == ["rahul@example.com"]
    assert [url for url, _ in google.calls] == [
        f"{CALENDAR_URL}?conferenceDataVersion=1&sendUpdates=all",
        GMAIL_URL,
    ]


async def test_nothing_sent_without_google_or_smtp(test_session, user) -> None:
    res = await _send(test_session, user, _FakeGoogle({}), ["rahul@example.com"])

    assert res["calendar_created"] is False
    assert res["sent_to"] == []
    assert res["failed_to"] == ["rahul@example.com"]
    assert res["error"] == "No Google account with calendar access is connected"


async def test_confirming_a_past_slot_fails(test_session, user) -> None:
    with pytest.raises(MeetingTimeError, match="already passed"):
        await CommunicationService.send_meeting_invitations(
            user_id=str(user.id),
            title="Old",
            date=None,
            start_time=None,
            attendees=[],
            session=test_session,
            start_at="2026-01-01T10:00:00+05:30",
        )


# ---------------------------------------------------------------------------
# Confirmation outcome
# ---------------------------------------------------------------------------


async def _confirm_with(test_session, user, outcome: Any) -> ActionProposal:
    proposal = await CommunicationService.schedule_meeting_action(
        user_id=str(user.id),
        title="Project sync",
        date="tomorrow",
        start_time="4 pm",
        attendees=["rahul@example.com"],
        session=test_session,
    )
    mock = (
        AsyncMock(side_effect=outcome)
        if isinstance(outcome, Exception)
        else AsyncMock(return_value=outcome)
    )
    with patch.object(CommunicationService, "send_meeting_invitations", mock):
        return await ActionService.confirm_action(
            user_id=str(user.id), proposal_id=str(proposal.id), confirmed=True, session=test_session
        )


async def test_confirm_marks_failed_when_nothing_went_through(test_session, user) -> None:
    proposal = await _confirm_with(
        test_session,
        user,
        {
            "calendar_created": False,
            "sent_to": [],
            "failed_to": ["rahul@example.com"],
            "error": "No Google account with calendar access is connected",
        },
    )
    assert proposal.status == "failed"
    message = CommunicationService.describe_meeting_outcome(proposal.status, proposal.parameters)
    assert message == (
        "I couldn't schedule 'Project sync': No Google account with calendar access is connected."
    )


async def test_confirm_records_unexpected_errors_as_failed(test_session, user) -> None:
    proposal = await _confirm_with(test_session, user, RuntimeError("boom"))
    assert proposal.status == "failed"
    assert proposal.parameters["error"] == "Something went wrong while creating the meeting"


async def test_confirm_reports_exactly_who_was_invited(test_session, user) -> None:
    proposal = await _confirm_with(
        test_session,
        user,
        {
            "calendar_created": True,
            "meet_link": "https://meet.google.com/real-link-abc",
            "sent_to": ["rahul@example.com"],
            "failed_to": ["b@example.com"],
            "no_email": ["Priya"],
            "when": "Wed 16 Dec 2026 at 4:00 PM IST",
        },
    )
    assert proposal.status == "executed"
    message = CommunicationService.describe_meeting_outcome(proposal.status, proposal.parameters)
    assert "Google Meet link: https://meet.google.com/real-link-abc." in message
    assert "Invitations sent to rahul@example.com." in message
    assert "Invitations failed for b@example.com." in message
    assert "Not invited, no email address for Priya." in message


async def test_confirm_endpoint_returns_honest_outcome(client, auth_headers) -> None:
    proposed = await client.post(
        "/communications/meetings/schedule",
        headers=auth_headers,
        json={
            "title": "Project sync",
            "date": "tomorrow",
            "time": "4 pm",
            "attendees": ["rahul@example.com"],
        },
    )
    assert proposed.status_code == 201
    assert proposed.json()["meet_link"] is None

    with patch.object(CommunicationService, "send_real_email_via_smtp", return_value=False):
        confirmed = await client.post(
            f"/actions/{proposed.json()['proposal_id']}/confirm",
            headers=auth_headers,
            json={"confirmed": True},
        )

    body = confirmed.json()
    assert confirmed.status_code == 200
    assert body["status"] == "failed"
    assert body["parameters"]["failed_to"] == ["rahul@example.com"]
    assert body["outcome"] == (
        "I couldn't schedule 'Project sync': No Google account with calendar access is connected."
    )
