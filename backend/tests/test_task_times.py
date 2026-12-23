"""Times for tasks and habits land where the user meant them: "subh 5 baje uthna" is 5 AM,
an unclear "5 baje" is asked about, a missing time is asked for, a habit's time can be
changed, and the briefing told late in the day doesn't announce the morning's habits."""

from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

from app.models.reminder import Reminder
from app.models.task import Task, TaskKind
from app.services.briefing_service import DayPlan, compose, day_plan
from app.services.request_understanding import build_prompt, parse_reply
from app.services.task_commands import (
    TaskCommand,
    TaskTimeError,
    carry_out_task,
    parse_task_command,
    resolve_due,
    task_clock,
)
from app.services.turn_requests import from_understanding, open_task_titles

IST = ZoneInfo("Asia/Kolkata")


@pytest.fixture
async def in_india(test_session, user):
    user.preferences = {"timezone": "Asia/Kolkata"}
    await test_session.commit()
    return user


# --- reading the time ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("time_text", "said", "expected"),
    [
        ("5 baje", "roz subh 5 baje uth kar padhna hai", time(5)),
        ("5 baje", "kal subah 5 baje", time(5)),
        ("5 baje", "subha 5 baje", time(5)),
        ("5 baje", "savere 5 baje", time(5)),
        ("5 baje", "सुबह 5 बजे", time(5)),
        ("5 baje subah", "", time(5)),
        ("5 baje", "shaam 5 baje gym", time(17)),
        ("9 baje", "raat 9 baje padhna", time(21)),
        ("5 baje", "5 baje uthna hai roz", time(5)),
        ("11 baje", "11 baje so jana hai", time(23)),
        ("6 baje", "subah gym, shaam 6 baje padhai", time(18)),
        ("2 baje", "2 baje dawai leni hai", time(14)),
        ("12 baje", "12 baje lunch", time(12)),
        ("12 baje", "raat 12 baje", time(0)),
        ("2 baje", "raat 2 baje tak padhna", time(2)),
        ("6:30 baje", "subah 6:30 baje", time(6, 30)),
        ("6 am", "", time(6)),
        ("6 pm", "", time(18)),
        ("17:00", "", time(17)),
    ],
)
def test_the_time_is_read_as_meant(time_text, said, expected):
    assert task_clock(time_text, said) == expected


@pytest.mark.parametrize("time_text", ["5 baje", "8 baje", "11 baje", "5"])
def test_an_unclear_hour_is_asked_about_not_guessed(time_text):
    with pytest.raises(TaskTimeError) as e:
        task_clock(time_text, f"{time_text} bill bharna hai")
    assert "morning or evening" in e.value.question


def test_resolve_due_uses_their_words():
    now = datetime(2026, 12, 23, 16, 0, tzinfo=IST)
    due = resolve_due("kal", "5 baje", now, "kal subh 5 baje uthna")
    assert due is not None and due.at == datetime(2026, 12, 24, 5, 0, tzinfo=IST)
    with pytest.raises(TaskTimeError):
        resolve_due("kal", "5 baje", now, "kal 5 baje bill bharna")


def test_the_fallback_parser_reads_subh_as_morning():
    command = parse_task_command("roz subh 5 baje uth kar padhna yaad dila dena")
    assert command is not None
    assert (command.kind, command.task_kind, command.time) == ("add", TaskKind.HABIT, "5 am")
    assert "subh" not in (command.title or "").lower()


def test_gemini_form_keeps_their_words_and_drops_the_time_from_the_title():
    form = parse_reply(
        '{"action": "add_task", "task": "Subh 5 baje uth kar padhna", "task_kind": "habit",'
        ' "time": "5 baje"}'
    )
    request = from_understanding(form, ["roz subh 5 baje uth kar padhna hai"])
    command = request.payload
    assert command.title == "Uth kar padhna"
    assert task_clock(command.time, command.said) == time(5)


# --- adding, asking and changing -------------------------------------------------------------


async def test_a_morning_habit_said_as_subh_rings_in_the_morning(test_session, in_india):
    context = await carry_out_task(
        TaskCommand(
            kind="add",
            title="Uth kar padhna",
            time="5 baje",
            task_kind=TaskKind.HABIT,
            said="roz subh 5 baje uth kar padhna hai",
        ),
        str(in_india.id),
        test_session,
        "Asia/Kolkata",
    )
    assert "every day at 5 AM" in context
    [task] = (await test_session.scalars(select(Task))).all()
    assert task.remind_time == "05:00"


async def test_an_unclear_habit_time_is_asked_and_nothing_is_added(test_session, in_india):
    context = await carry_out_task(
        TaskCommand(
            kind="add", title="Padhna", time="5 baje", task_kind=TaskKind.HABIT, said="5 baje"
        ),
        str(in_india.id),
        test_session,
        "Asia/Kolkata",
    )
    assert "[TASK: NEEDS DETAIL]" in context and "morning or evening" in context
    assert (await test_session.scalars(select(Task))).all() == []


async def test_a_habit_without_a_time_asks_when_to_remind(test_session, in_india):
    context = await carry_out_task(
        TaskCommand(kind="add", title="3 hour padhna", task_kind=TaskKind.HABIT),
        str(in_india.id),
        test_session,
        "Asia/Kolkata",
    )
    assert 'Added a daily habit: "3 hour padhna"' in context
    assert "ask at what time each day" in context


async def test_a_task_without_a_time_asks_and_one_with_a_time_does_not(test_session, in_india):
    no_time = await carry_out_task(
        TaskCommand(kind="add", title="Bill bharna"), str(in_india.id), test_session, "Asia/Kolkata"
    )
    assert "They gave no time" in no_time
    timed = await carry_out_task(
        TaskCommand(kind="add", title="Doodh lana", date="kal", time="6 pm"),
        str(in_india.id),
        test_session,
        "Asia/Kolkata",
    )
    assert "They gave no time" not in timed and "Don't ask follow-up questions." in timed


async def test_a_habit_time_can_be_set_and_the_old_reminder_goes(test_session, in_india):
    user_id = str(in_india.id)
    habit = Task(user_id=user_id, title="Gym jana", kind=TaskKind.HABIT, remind_time="23:58")
    test_session.add(habit)
    await test_session.commit()
    old = Reminder(
        task_id=habit.id,
        user_id=user_id,
        reminder_time=datetime.now(UTC).replace(tzinfo=None) + timedelta(hours=2),
    )
    test_session.add(old)
    await test_session.commit()
    context = await carry_out_task(
        TaskCommand(kind="reschedule", title="gym", time="7 baje", said="gym ka time subah 7 baje"),
        user_id,
        test_session,
        "Asia/Kolkata",
    )
    assert "[TASK: HABIT TIME SET]" in context and "every day at 7 AM" in context
    await test_session.refresh(habit)
    assert habit.remind_time == "07:00"
    left = (await test_session.scalars(select(Reminder.id).where(Reminder.id == old.id))).all()
    assert left == []


# --- "gym gaya tha" ticks off the habit -------------------------------------------------------


async def test_understanding_sees_what_is_still_open(test_session, in_india):
    from app.models.task import HabitCheckin

    user_id = str(in_india.id)
    gym = Task(user_id=user_id, title="Gym jana", kind=TaskKind.HABIT)
    wake = Task(user_id=user_id, title="Subah uthna", kind=TaskKind.HABIT)
    bill = Task(user_id=user_id, title="Bill bharna")
    test_session.add_all([gym, wake, bill])
    await test_session.commit()
    today = datetime.now(IST).date()
    test_session.add(HabitCheckin(task_id=gym.id, user_id=user_id, day=today, done=True))
    await test_session.commit()
    titles = await open_task_titles(user_id, test_session, "Asia/Kolkata")
    assert "Subah uthna (daily habit)" in titles and "Bill bharna" in titles
    assert not any(t.startswith("Gym jana") for t in titles)
    prompt = build_prompt(
        [{"role": "user", "content": "gym gaya tha"}],
        datetime.now(IST),
        "Asia/Kolkata",
        open_tasks=titles,
    )
    assert "OPEN TASKS AND HABITS" in prompt and "  - Subah uthna (daily habit)" in prompt


# --- the briefing told late in the day -------------------------------------------------------


async def test_a_habit_whose_time_has_passed_is_asked_about(test_session, in_india):
    user_id = str(in_india.id)
    test_session.add_all(
        [
            Task(user_id=user_id, title="Subah uthna", kind=TaskKind.HABIT, remind_time="05:00"),
            Task(user_id=user_id, title="Gym jana", kind=TaskKind.HABIT, remind_time="18:00"),
            Task(user_id=user_id, title="Padhna", kind=TaskKind.HABIT),
        ]
    )
    await test_session.commit()
    now = datetime.now(IST).replace(hour=16, minute=0, second=0, microsecond=0)
    plan = await day_plan(in_india, test_session, now)
    assert plan.habits_passed == ["Subah uthna (5 AM)"]
    assert sorted(plan.habits) == ["Gym jana (6 PM)", "Padhna"]
    text = compose(plan)
    assert "Inka time nikal gaya, ho gaye hon to bata dena, tick kar dungi: Subah uthna" in text
    assert "Aaj ki aadatein:" in text and "Subah uthna" not in text.split("Inka time")[0]


def test_a_plan_with_only_passed_habits_is_not_empty():
    plan = DayPlan(habits_passed=["Subah uthna (5 AM)"], calendar="ok")
    assert not plan.is_empty
    assert "koi meeting ya pending kaam nahi" not in compose(plan)


def test_a_time_answer_without_its_time_in_the_form_still_moves_the_habit():
    form = parse_reply('{"action": "reschedule_task", "task": "3 ghante padhna"}')
    request = from_understanding(form, ["roz 3 ghante padhna hai track karo", "shaam 7 baje"])
    command = request.payload
    assert (command.kind, command.title, command.time) == (
        "reschedule",
        "3 ghante padhna",
        "7 baje",
    )
    assert task_clock(command.time, command.said) == time(19)
