"""The full task cycle: one-off tasks for a day, daily habits and goals with deadlines;
done, failed, missed and overdue; Raghvi asking once about what slipped."""

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.models.reminder import Reminder
from app.models.task import HabitCheckin, Task, TaskKind, TaskStatus
from app.services.briefing_service import DayPlan, compose, day_plan
from app.services.request_understanding import parse_reply
from app.services.scheduler import run_due_reminders
from app.services.task_commands import TaskCommand, carry_out_task, parse_task_command
from app.services.task_lifecycle import (
    GOAL_DEFAULT_DAYS,
    check_off_habit,
    close_days,
    default_due,
    follow_up_context,
    habit_states,
    streak_from,
)
from app.services.turn_requests import TurnRequest, carry_out, from_understanding

IST = ZoneInfo("Asia/Kolkata")


def utc(dt: datetime) -> datetime:
    return dt.astimezone(UTC).replace(tzinfo=None)


def ist(day: date, hour: int = 9, minute: int = 0) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=IST)


@pytest.fixture
async def in_india(test_session, user):
    user.preferences = {"timezone": "Asia/Kolkata"}
    await test_session.commit()
    return user


def today_ist() -> date:
    return datetime.now(IST).date()


async def _task(session, user_id, title, **fields) -> Task:
    task = Task(user_id=user_id, title=title, **fields)
    session.add(task)
    await session.commit()
    return task


# --- the end of the day --------------------------------------------------------------------


async def test_a_one_off_task_fails_when_its_day_ends(test_session, in_india):
    user_id = str(in_india.id)
    day = date(2026, 12, 22)
    yesterday = await _task(test_session, user_id, "Rent", due_date=utc(ist(day, 18)))
    today = await _task(test_session, user_id, "Milk", due_date=utc(ist(day + timedelta(1), 9)))
    goal = await _task(
        test_session, user_id, "Python", kind=TaskKind.GOAL, due_date=utc(ist(day, 9))
    )
    done = await _task(
        test_session,
        user_id,
        "Done",
        due_date=utc(ist(day, 9)),
        status=TaskStatus.COMPLETED,
    )

    # 00:10 on the 23rd in India (still the 22nd in UTC).
    counts = await close_days(test_session, now=ist(day + timedelta(1), 0, 10))

    assert counts["failed"] == 1
    for task in (yesterday, today, goal, done):
        await test_session.refresh(task)
    assert yesterday.status == TaskStatus.FAILED and yesterday.failed_at is not None
    assert today.status == TaskStatus.PENDING
    assert goal.status == TaskStatus.PENDING  # a goal is overdue, never failed by itself
    assert done.status == TaskStatus.COMPLETED


async def test_a_task_is_not_failed_before_midnight_in_the_users_time(test_session, in_india):
    day = date(2026, 12, 22)
    task = await _task(test_session, str(in_india.id), "Rent", due_date=utc(ist(day, 18)))
    await close_days(test_session, now=ist(day, 23, 50))
    await test_session.refresh(task)
    assert task.status == TaskStatus.PENDING


async def test_missed_habit_days_are_written_and_the_streak_counts_done_days(
    test_session, in_india
):
    user_id = str(in_india.id)
    day = date(2026, 12, 22)
    habit = await _task(
        test_session, user_id, "Gym", kind=TaskKind.HABIT, created_at=utc(ist(day - timedelta(4)))
    )
    for d in (day - timedelta(3), day - timedelta(2), day - timedelta(1)):
        test_session.add(HabitCheckin(task_id=habit.id, user_id=user_id, day=d, done=True))
    await test_session.commit()

    counts = await close_days(test_session, now=ist(day, 10))
    assert counts["missed"] == 1  # the first day, never checked off
    states = await habit_states([habit], day, test_session)
    assert states[habit.id].streak == 3 and states[habit.id].done_today is False

    assert await check_off_habit(habit, day, test_session) is True
    assert await check_off_habit(habit, day, test_session) is False  # once a day
    states = await habit_states([habit], day, test_session)
    assert states[habit.id].streak == 4 and states[habit.id].done_today is True
    await test_session.refresh(habit)
    assert habit.status == TaskStatus.PENDING  # a habit stays open


def test_streak_runs_back_from_today_or_yesterday():
    today = date(2026, 12, 22)
    days = {today - timedelta(d) for d in (1, 2, 3, 5)}
    assert streak_from(days, today) == 3
    assert streak_from(days | {today}, today) == 4
    assert streak_from({today - timedelta(2)}, today) == 0


async def test_habit_reminder_is_set_for_today_and_dropped_once_done(test_session, in_india):
    user_id = str(in_india.id)
    day = date(2026, 12, 22)
    habit = await _task(
        test_session,
        user_id,
        "Padhai",
        kind=TaskKind.HABIT,
        remind_time="18:30",
        created_at=utc(ist(day, 8)),
    )
    assert (await close_days(test_session, now=ist(day, 10)))["reminders"] == 1
    assert (await close_days(test_session, now=ist(day, 10, 15)))["reminders"] == 0  # once
    [reminder] = (await test_session.scalars(select(Reminder))).all()
    assert reminder.reminder_time == utc(ist(day, 18, 30))

    await check_off_habit(habit, day, test_session)
    await test_session.commit()
    assert (await test_session.scalars(select(Reminder))).all() == []


async def test_failed_and_dropped_tasks_do_not_ring(test_session, user):
    user_id = str(user.id)
    past = datetime.now(UTC).replace(tzinfo=None) - timedelta(minutes=1)
    for status in (TaskStatus.FAILED, TaskStatus.ARCHIVED):
        task = await _task(test_session, user_id, status, status=status)
        test_session.add(Reminder(task_id=task.id, user_id=user_id, reminder_time=past))
    await test_session.commit()
    assert await run_due_reminders(test_session) == 0


# --- asking about what slipped -------------------------------------------------------------


async def test_raghvi_asks_once_about_a_failed_task(test_session, in_india):
    user_id = str(in_india.id)
    now = datetime.now(UTC)
    yesterday = now.astimezone(IST).date() - timedelta(days=1)
    task = await _task(
        test_session,
        user_id,
        "Pay rent",
        status=TaskStatus.FAILED,
        due_date=utc(ist(yesterday, 18)),
        failed_at=now.replace(tzinfo=None),
    )

    context = await follow_up_context(user_id, test_session, "Asia/Kolkata", now)
    assert context.startswith("[TASK CHECK-IN]")
    assert '"Pay rent" was for yesterday' in context and "reschedule" in context
    assert "ONE practical tip" in context
    await test_session.refresh(task)
    assert task.followed_up_at is not None
    # Asked once: not again on the next message.
    assert await follow_up_context(user_id, test_session, "Asia/Kolkata", now) is None


async def test_check_in_covers_missed_habits_and_overdue_goals_at_most_two(test_session, in_india):
    user_id = str(in_india.id)
    now = datetime.now(UTC)
    today = now.astimezone(IST).date()
    habit = await _task(
        test_session,
        user_id,
        "Gym",
        kind=TaskKind.HABIT,
        created_at=utc(ist(today - timedelta(5))),
    )
    test_session.add(
        HabitCheckin(task_id=habit.id, user_id=user_id, day=today - timedelta(1), done=False)
    )
    await _task(
        test_session,
        user_id,
        "Python seekhna",
        kind=TaskKind.GOAL,
        due_date=utc(ist(today - timedelta(2))),
        reschedule_count=3,
    )
    await _task(
        test_session,
        user_id,
        "Another goal",
        kind=TaskKind.GOAL,
        due_date=utc(ist(today - timedelta(1))),
    )
    await test_session.commit()

    context = await follow_up_context(user_id, test_session, "Asia/Kolkata", now)
    assert context.count("\n- ") == 2
    assert 'Daily habit "Gym" was missed yesterday' in context
    assert 'Goal "Python seekhna" passed its deadline' in context
    assert "moved 3 times" in context
    # The third comes up next time.
    later = await follow_up_context(user_id, test_session, "Asia/Kolkata", now)
    assert '"Another goal"' in later


async def test_a_plain_chat_turn_carries_the_check_in(test_session, in_india):
    user_id = str(in_india.id)
    now = datetime.now(UTC)
    await _task(
        test_session,
        user_id,
        "Pay rent",
        status=TaskStatus.FAILED,
        due_date=utc(ist(now.astimezone(IST).date() - timedelta(1), 18)),
        failed_at=now.replace(tzinfo=None),
    )
    outcome = await carry_out(TurnRequest("none"), "hi kaisi ho", user_id, test_session, "UTC")
    assert outcome.handled is False
    assert "[TASK CHECK-IN]" in outcome.context


# --- adding, finishing, moving, dropping ---------------------------------------------------


async def test_a_one_off_task_without_a_day_is_for_today(test_session, in_india):
    context = await carry_out_task(
        TaskCommand(kind="add", title="Doodh lana"), str(in_india.id), test_session, "Asia/Kolkata"
    )
    assert 'Added to their list for today: "Doodh lana"' in context
    [task] = (await test_session.scalars(select(Task))).all()
    assert task.kind == TaskKind.TASK
    assert task.due_date.replace(tzinfo=UTC).astimezone(IST).date() == today_ist()


async def test_a_goal_without_a_deadline_gets_a_week_and_says_so(test_session, in_india):
    context = await carry_out_task(
        TaskCommand(kind="add", title="Python seekhna", task_kind=TaskKind.GOAL),
        str(in_india.id),
        test_session,
        "Asia/Kolkata",
    )
    assert 'Added a goal: "Python seekhna"' in context
    assert f"set to {GOAL_DEFAULT_DAYS} days from today" in context
    [task] = (await test_session.scalars(select(Task))).all()
    due = task.due_date.replace(tzinfo=UTC).astimezone(IST).date()
    assert (due - today_ist()).days == GOAL_DEFAULT_DAYS


async def test_a_habit_is_added_with_its_daily_time(test_session, in_india):
    context = await carry_out_task(
        TaskCommand(kind="add", title="Gym jaana", time="6 am", task_kind=TaskKind.HABIT),
        str(in_india.id),
        test_session,
        "Asia/Kolkata",
    )
    assert 'Added a daily habit: "Gym jaana"' in context and "every day at 6 AM" in context
    [task] = (await test_session.scalars(select(Task))).all()
    assert (task.kind, task.remind_time, task.due_date) == (TaskKind.HABIT, "06:00", None)


async def test_finishing_a_habit_checks_off_today_only(test_session, in_india):
    user_id = str(in_india.id)
    habit = await _task(test_session, user_id, "Gym", kind=TaskKind.HABIT)
    context = await carry_out_task(
        TaskCommand(kind="complete", title="gym"), user_id, test_session, "Asia/Kolkata"
    )
    assert "Checked off today" in context
    await test_session.refresh(habit)
    assert habit.status == TaskStatus.PENDING
    [checkin] = (await test_session.scalars(select(HabitCheckin))).all()
    assert checkin.done and checkin.day == today_ist()


async def test_a_failed_task_can_be_given_another_day(test_session, in_india):
    user_id = str(in_india.id)
    task = await _task(
        test_session,
        user_id,
        "Pay rent",
        status=TaskStatus.FAILED,
        failed_at=datetime.now(UTC).replace(tzinfo=None),
        due_date=utc(ist(today_ist() - timedelta(1), 9)),
        reschedule_count=2,
    )
    tomorrow = (today_ist() + timedelta(1)).isoformat()
    context = await carry_out_task(
        TaskCommand(kind="reschedule", title="rent", date=tomorrow, time="10 am"),
        user_id,
        test_session,
        "Asia/Kolkata",
    )
    assert "[TASK: MOVED]" in context and "tomorrow 10 AM" in context
    assert "marked not done; it is open again" in context
    assert "moved 3 times" in context
    await test_session.refresh(task)
    assert task.status == TaskStatus.PENDING and task.failed_at is None
    assert task.reschedule_count == 3
    assert task.due_date == utc(datetime.fromisoformat(f"{tomorrow}T10:00").replace(tzinfo=IST))


async def test_dropping_keeps_it_in_history(test_session, in_india):
    user_id = str(in_india.id)
    task = await _task(test_session, user_id, "Gym", kind=TaskKind.HABIT)
    context = await carry_out_task(
        TaskCommand(kind="drop", title="gym"), user_id, test_session, "Asia/Kolkata"
    )
    assert 'Stopped the daily habit "Gym"' in context
    await test_session.refresh(task)
    assert task.status == TaskStatus.ARCHIVED and task.deleted_at is None


async def test_a_habit_has_no_day_to_move(test_session, in_india):
    user_id = str(in_india.id)
    await _task(test_session, user_id, "Gym", kind=TaskKind.HABIT)
    context = await carry_out_task(
        TaskCommand(kind="reschedule", title="gym", date="kal"), user_id, test_session, "UTC"
    )
    assert "[TASK: NEEDS DETAIL]" in context and "daily habit" in context


async def test_the_list_shows_habits_goals_and_what_was_not_done(test_session, in_india):
    user_id = str(in_india.id)
    today = today_ist()
    await _task(test_session, user_id, "Milk", due_date=utc(ist(today, 9)))
    habit = await _task(test_session, user_id, "Gym", kind=TaskKind.HABIT)
    test_session.add(HabitCheckin(task_id=habit.id, user_id=user_id, day=today, done=True))
    await _task(
        test_session,
        user_id,
        "Python",
        kind=TaskKind.GOAL,
        due_date=utc(ist(today + timedelta(5))),
    )
    await _task(
        test_session,
        user_id,
        "Rent",
        status=TaskStatus.FAILED,
        failed_at=datetime.now(UTC).replace(tzinfo=None),
        due_date=utc(ist(today - timedelta(1), 18)),
    )
    context = await carry_out_task(TaskCommand(kind="view"), user_id, test_session, "Asia/Kolkata")
    assert "Tasks for today: Milk" in context
    assert "Daily habits: Gym (done today, 1-day streak)" in context
    assert "Goals: Python (deadline" in context and "5 days left" in context
    assert "Not done recently: Rent (yesterday 6 PM)" in context


# --- understanding -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "roz subah 6 baje gym jaana yaad dila dena",
            TaskCommand(kind="add", title="Gym jaana", time="6 am", task_kind=TaskKind.HABIT),
        ),
        (
            "rent wala task kal pe shift kar do",
            TaskCommand(kind="reschedule", title="Rent", date="kal"),
        ),
        ("gym wala chhod do", TaskCommand(kind="drop", title="Gym")),
        (
            "move the report to friday",
            TaskCommand(kind="reschedule", title="Report", date="friday"),
        ),
    ],
)
def test_lifecycle_requests_are_recognised(text, expected):
    assert parse_task_command(text) == expected


def test_gemini_forms_for_kinds_moves_and_drops():
    habit = from_understanding(
        parse_reply(
            '{"action": "add_task", "task": "padhai", "task_kind": "habit", "time": "9 pm"}'
        ),
        [],
    )
    assert habit.payload == TaskCommand(
        kind="add", title="Padhai", time="9 pm", task_kind=TaskKind.HABIT
    )
    moved = from_understanding(
        parse_reply('{"action": "reschedule_task", "task": "rent", "date": "2026-12-24"}'), []
    )
    assert moved.payload == TaskCommand(kind="reschedule", title="rent", date="2026-12-24")
    asks = from_understanding(parse_reply('{"action": "reschedule_task", "task": "rent"}'), [])
    assert asks.payload.kind == "needs_detail"
    dropped = from_understanding(parse_reply('{"action": "drop_task", "task": "gym"}'), [])
    assert dropped.payload == TaskCommand(kind="drop", title="gym")


# --- noticed tasks -------------------------------------------------------------------------


async def test_noticed_tasks_get_their_kind_and_deadline(test_session, in_india):
    from app.services.task_extractor import ExtractionContext, TaskExtractor

    now = datetime.now(IST)
    created = await TaskExtractor.create_tasks_from_extraction(
        str(in_india.id),
        [
            {"title": "Python seekhna", "kind": "goal"},
            {"title": "Padhai", "kind": "habit", "time": "9 pm"},
            {"title": "Doodh lana", "kind": "task"},
        ],
        test_session,
        context=ExtractionContext(now=now, timezone="Asia/Kolkata"),
    )
    by_title = {t.title: t for t in created}
    goal_day = by_title["Python seekhna"].due_date.replace(tzinfo=UTC).astimezone(IST).date()
    assert (goal_day - now.date()).days == GOAL_DEFAULT_DAYS
    assert (by_title["Padhai"].kind, by_title["Padhai"].remind_time) == ("habit", "21:00")
    milk_day = by_title["Doodh lana"].due_date.replace(tzinfo=UTC).astimezone(IST).date()
    assert milk_day == now.date()


# --- the morning briefing ------------------------------------------------------------------


def test_briefing_names_habits_goals_and_what_was_missed():
    text = compose(
        DayPlan(
            habits=["Gym"],
            goals=[("Python", 5), ("Report", 0)],
            missed=["Rent"],
            calendar="ok",
        )
    )
    assert "Roz ki aadatein: Gym." in text
    assert "Goals: Python (5 din baaki), Report (aaj deadline)." in text
    assert "Kal reh gaye: Rent." in text


async def test_day_plan_sorts_tasks_by_kind(test_session, in_india):
    user_id = str(in_india.id)
    now = datetime.now(IST)
    today = now.date()
    habit = await _task(test_session, user_id, "Gym", kind=TaskKind.HABIT)
    await _task(test_session, user_id, "Padhai", kind=TaskKind.HABIT)
    test_session.add(HabitCheckin(task_id=habit.id, user_id=user_id, day=today, done=True))
    await _task(
        test_session, user_id, "Python", kind=TaskKind.GOAL, due_date=utc(ist(today + timedelta(3)))
    )
    await _task(
        test_session,
        user_id,
        "Rent",
        status=TaskStatus.FAILED,
        failed_at=datetime.now(UTC).replace(tzinfo=None),
        due_date=utc(ist(today - timedelta(1), 18)),
    )
    await test_session.commit()
    plan = await day_plan(in_india, test_session, now)
    assert plan.habits == ["Padhai"]  # Gym is done today
    assert plan.goals == [("Python", 3)]
    assert plan.missed == ["Rent"]


# --- the app's API -------------------------------------------------------------------------


async def test_api_creates_each_kind_with_a_deadline(client: AsyncClient, auth_headers: dict):
    one_off = (await client.post("/tasks", json={"title": "Milk"}, headers=auth_headers)).json()
    goal = (
        await client.post("/tasks", json={"title": "Python", "kind": "goal"}, headers=auth_headers)
    ).json()
    habit = (
        await client.post(
            "/tasks",
            json={"title": "Gym", "kind": "habit", "remind_time": "06:30"},
            headers=auth_headers,
        )
    ).json()
    assert one_off["kind"] == "task" and one_off["due_date"] is not None
    goal_due = datetime.fromisoformat(goal["due_date"])
    assert (goal_due - datetime.now(UTC).replace(tzinfo=None)).days >= GOAL_DEFAULT_DAYS - 1
    assert habit["kind"] == "habit" and habit["due_date"] is None
    assert habit["remind_time"] == "06:30"


async def test_api_completing_a_habit_checks_off_today(client: AsyncClient, auth_headers: dict):
    habit = (
        await client.post("/tasks", json={"title": "Gym", "kind": "habit"}, headers=auth_headers)
    ).json()
    done = (await client.post(f"/tasks/{habit['id']}/complete", headers=auth_headers)).json()
    assert done["status"] == "pending"
    assert done["done_today"] is True and done["streak"] == 1
    listed = (await client.get("/tasks", headers=auth_headers)).json()
    assert listed["tasks"][0]["done_today"] is True
    assert "failed_count" in listed


async def test_api_rejects_a_bad_kind_or_time(client: AsyncClient, auth_headers: dict):
    bad_kind = await client.post(
        "/tasks", json={"title": "X", "kind": "weekly"}, headers=auth_headers
    )
    bad_time = await client.post(
        "/tasks", json={"title": "X", "kind": "habit", "remind_time": "25:00"}, headers=auth_headers
    )
    assert bad_kind.status_code == 422 and bad_time.status_code == 422


async def test_api_status_filter_still_works(client: AsyncClient, auth_headers: dict):
    task = (await client.post("/tasks", json={"title": "Milk"}, headers=auth_headers)).json()
    await client.post(f"/tasks/{task['id']}/complete", headers=auth_headers)
    done = (await client.get("/tasks?status=completed", headers=auth_headers)).json()
    assert [t["title"] for t in done["tasks"]] == ["Milk"]


async def test_api_edit_stores_an_aware_deadline_in_utc(client: AsyncClient, auth_headers: dict):
    task = (await client.post("/tasks", json={"title": "Milk"}, headers=auth_headers)).json()
    edited = await client.patch(
        f"/tasks/{task['id']}",
        json={"due_date": "2026-12-24T09:00:00+05:30"},
        headers=auth_headers,
    )
    assert edited.status_code == 200
    assert datetime.fromisoformat(edited.json()["due_date"]).replace(tzinfo=None) == datetime(
        2026, 12, 24, 3, 30
    )


async def test_api_trying_a_failed_task_again_counts_the_move(
    client: AsyncClient, auth_headers: dict
):
    task = (await client.post("/tasks", json={"title": "Milk"}, headers=auth_headers)).json()
    url = f"/tasks/{task['id']}"
    failed = (await client.patch(url, json={"status": "failed"}, headers=auth_headers)).json()
    assert failed["status"] == "failed" and failed["failed_at"] is not None
    again = (await client.patch(url, json={"status": "pending"}, headers=auth_headers)).json()
    assert again["status"] == "pending" and again["failed_at"] is None
    assert again["reschedule_count"] == 1


async def test_api_a_deleted_task_cannot_be_ticked_or_edited(
    client: AsyncClient, auth_headers: dict
):
    """A stale screen ticking a task the user already deleted must not bring it back."""
    for kind in ("task", "habit"):
        task = (
            await client.post("/tasks", json={"title": "Milk", "kind": kind}, headers=auth_headers)
        ).json()
        url = f"/tasks/{task['id']}"
        assert (await client.delete(url, headers=auth_headers)).status_code == 204
        ticked = await client.post(f"{url}/complete", headers=auth_headers)
        edited = await client.patch(url, json={"title": "Eggs"}, headers=auth_headers)
        assert ticked.status_code == 404 and edited.status_code == 404
    listed = (await client.get("/tasks", headers=auth_headers)).json()
    assert listed["tasks"] == [] and listed["total"] == 0


def test_default_due_per_kind():
    now = datetime(2026, 12, 22, 20, tzinfo=IST)
    assert default_due("habit", "Asia/Kolkata", now) is None
    assert default_due("task", "Asia/Kolkata", now) == utc(ist(date(2026, 12, 22), 9))
    assert default_due("goal", "Asia/Kolkata", now) == utc(ist(date(2026, 12, 29), 9))
