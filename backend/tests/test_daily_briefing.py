"""Raghvi's daily briefing: on by default, at the user's own morning time, naming what they
really have on today (calendar events and tasks), once a day on the phone and once in the
chat."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.models.device_token import DeviceToken
from app.models.message import Message
from app.models.task import Task
from app.services import briefing_service
from app.services.briefing_service import (
    CALENDAR_FAILED,
    CALENDAR_NOT_CONNECTED,
    CALENDAR_OK,
    CALENDAR_RECONNECT,
    DayPlan,
    compose,
    day_plan,
    greeting,
    is_due,
)
from app.services.push import FakePushProvider, PushService
from app.services.scheduler import run_daily_briefings

IST = ZoneInfo("Asia/Kolkata")


def at(hour: int, minute: int = 0, day: int = 22) -> datetime:
    return datetime(2026, 12, day, hour, minute, tzinfo=IST)


@pytest.fixture
def fake_push():
    provider = FakePushProvider()
    PushService.set_provider(provider)
    yield provider
    PushService.set_provider(None)


# --- the words ----------------------------------------------------------------------------


def test_briefing_names_events_tasks_and_overdue_in_hinglish():
    plan = DayPlan(
        events=[(at(10), "Design review"), (at(16, 30), "Rahul call")],
        due_today=[(at(18), "Gym"), (None, "Rent bharna")],
        overdue=["Electricity bill"],
        calendar=CALENDAR_OK,
    )
    assert compose(plan) == (
        "Aaj calendar par 2 cheezein hain: 10 AM Design review, 4:30 PM Rahul call. "
        "Aaj ke kaam: Gym (6 PM), Rent bharna. Pichhle pending: Electricity bill."
    )


def test_a_long_list_names_a_few_and_counts_the_rest():
    plan = DayPlan(overdue=[f"Kaam {i}" for i in range(1, 7)], calendar=CALENDAR_OK)
    assert compose(plan) == "Pichhle pending: Kaam 1, Kaam 2, Kaam 3, Kaam 4 (+2 aur)."


def test_an_empty_day_says_so_honestly():
    assert "koi meeting ya pending kaam nahi" in compose(DayPlan(calendar=CALENDAR_OK))
    # Without a calendar, Raghvi can't say there are no meetings.
    text = compose(DayPlan(calendar=CALENDAR_NOT_CONNECTED))
    assert "meeting" not in text.split(".")[0]
    assert "Google account connect" in text


@pytest.mark.parametrize(
    ("calendar", "words"),
    [
        (CALENDAR_RECONNECT, "dobara connect"),
        (CALENDAR_FAILED, "check nahi ho paaya"),
    ],
)
def test_a_calendar_that_could_not_be_read_is_mentioned(calendar, words):
    assert words in compose(DayPlan(overdue=["X"], calendar=calendar))


def test_greeting_follows_the_users_clock():
    assert greeting("Vishal", at(8)) == "Good morning, Vishal!"
    assert greeting("Vishal", at(14)) == "Good afternoon, Vishal!"
    assert greeting(None, at(20)) == "Good evening!"


# --- when -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("prefs", "now", "due"),
    [
        ({}, at(7, 59), False),  # before the default 8:00
        ({}, at(8, 0), True),
        ({}, at(11, 30), True),  # missed while the server slept: still sent
        ({}, at(12, 5), False),  # too late to call it a morning briefing
        ({"briefing_last_sent": "2026-12-22"}, at(9), False),  # once a day
        ({"briefing_last_sent": "2026-12-21"}, at(9), True),
        ({"briefing_opt_in": False}, at(9), False),
        # A time picked inside quiet hours (22-7) is what the user asked for.
        ({"morning_time": "06:30"}, at(6, 45), True),
        ({"morning_time": "06:30", "quiet_hours_end": 6}, at(6, 45), True),
        # A late catch-up does not ring inside quiet hours.
        ({"morning_time": "21:00"}, at(21, 30), True),
        ({"morning_time": "21:00"}, at(22, 30), False),
        ({"morning_time": "07:15"}, at(7, 10), False),  # before the picked time
        ({"morning_time": "07:15"}, at(7, 15), True),
        ({"morning_time": "bad"}, at(8, 10), True),  # falls back to 8:00
    ],
)
def test_briefing_is_due_at_the_users_morning_time(prefs, now, due):
    assert is_due(prefs, now) is due


# --- what (real data only) ----------------------------------------------------------------


def _naive_utc(dt: datetime) -> datetime:
    return dt.astimezone(UTC).replace(tzinfo=None)


async def test_day_plan_reads_today_from_the_users_tasks(test_session, user):
    now = at(9)
    test_session.add_all(
        [
            Task(user_id=str(user.id), title="Gym", due_date=_naive_utc(at(18))),
            Task(user_id=str(user.id), title="Bill", due_date=_naive_utc(at(20, day=20))),
            Task(user_id=str(user.id), title="Tomorrow", due_date=_naive_utc(at(10, day=23))),
            Task(
                user_id=str(user.id),
                title="Done",
                due_date=_naive_utc(at(18)),
                status="completed",
            ),
            Task(user_id=str(user.id), title="Someday"),
        ]
    )
    await test_session.commit()

    plan = await day_plan(user, test_session, now)

    assert [title for _, title in plan.due_today] == ["Gym"]
    assert plan.due_today[0][0] == at(18)  # in the user's time, not UTC
    assert plan.overdue == ["Bill"]
    assert plan.calendar == CALENDAR_NOT_CONNECTED and plan.events == []


async def test_briefing_lists_todays_calendar_events(test_session, user, monkeypatch):
    async def events(_user, _session, start, end):
        assert start == at(9) and end == at(0, day=23)
        return [(at(10), "Design review")], CALENDAR_OK

    monkeypatch.setattr(briefing_service, "_calendar_events", events)
    briefing = await briefing_service.BriefingService.get_daily_briefing(
        user, test_session, at(9).astimezone(UTC)
    )
    assert briefing.calendar == CALENDAR_OK
    assert briefing.events == [{"start": at(10).isoformat(), "title": "Design review"}]
    assert "10 AM Design review" in briefing.summary
    assert briefing.greeting.startswith("Good morning")


# --- delivery ----------------------------------------------------------------------------


async def test_morning_push_goes_once_a_day(test_session, user, fake_push):
    test_session.add(DeviceToken(user_id=str(user.id), token="tok"))
    test_session.add(Task(user_id=str(user.id), title="Gym", due_date=_naive_utc(at(18))))
    await test_session.commit()
    morning = at(8, 30).astimezone(UTC)

    assert await run_daily_briefings(test_session, morning - timedelta(hours=1)) == 0
    assert await run_daily_briefings(test_session, morning) == 1
    assert await run_daily_briefings(test_session, morning + timedelta(minutes=15)) == 0

    title, body = fake_push.sent[0][1].title, fake_push.sent[0][1].body
    assert title.startswith("Good morning")
    assert "Aaj ke kaam: Gym (6 PM)." in body
    assert (user.preferences or {})["briefing_last_sent"] == "2026-12-22"


async def test_morning_push_skips_users_without_premium(test_session, user, fake_push):
    user.created_at = datetime(2020, 1, 1, tzinfo=UTC)  # trial long over, never paid
    test_session.add(DeviceToken(user_id=str(user.id), token="tok"))
    await test_session.commit()
    assert await run_daily_briefings(test_session, at(8, 30).astimezone(UTC)) == 0
    assert fake_push.sent == []


async def test_chat_briefing_is_told_once_a_day(client, auth_headers):
    first = await client.post("/briefings/chat", headers=auth_headers)
    assert first.status_code == 200
    message = first.json()["message"]
    assert message["role"] == "assistant"
    assert message["content"].startswith("Good ")

    again = await client.post("/briefings/chat", headers=auth_headers)
    assert again.json() == {"message": None}

    history = (await client.get("/chat/history", headers=auth_headers)).json()["messages"]
    assert [m["content"] for m in history] == [message["content"]]


async def test_chat_briefing_stays_quiet_once_the_user_has_talked_today(test_session, user):
    from app.api.briefings import post_briefing_to_chat
    from app.services.chat import ChatService

    conversation = await ChatService.get_or_create_conversation(user.id, test_session)
    test_session.add(Message(conversation_id=conversation.id, role="user", content="hi"))
    await test_session.commit()

    assert await post_briefing_to_chat(user, test_session) == {"message": None}


async def test_chat_briefing_respects_briefings_being_off(client, auth_headers):
    off = {"opt_in": False, "quiet_hours_start": 22, "quiet_hours_end": 7, "morning_time": "08:00"}
    await client.patch("/briefings/preferences", headers=auth_headers, json=off)
    res = await client.post("/briefings/chat", headers=auth_headers)
    assert res.json() == {"message": None}


async def test_morning_time_must_be_a_clock_time(client, auth_headers):
    bad = {"opt_in": True, "quiet_hours_start": 22, "quiet_hours_end": 7, "morning_time": "8am"}
    res = await client.patch("/briefings/preferences", headers=auth_headers, json=bad)
    assert res.status_code == 422
