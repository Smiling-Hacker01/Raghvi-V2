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
    ("time_text", "expected"),
    [
        ("05:00", time(5)),
        ("17:30", time(17, 30)),
        ("00:00", time(0)),
        ("23:59", time(23, 59)),
        ("6 am", time(6)),
        ("6 pm", time(18)),
        ("6:30 PM", time(18, 30)),
    ],
)
def test_gemini_times_are_taken_as_written(time_text, expected):
    # Gemini decides morning or evening from meaning and writes 24-hour HH:MM.
    assert task_clock(time_text) == expected


@pytest.mark.parametrize(
    "time_text", ["5 baje", "8 baje", "11 baje", "2 baje", "12 baje", "5", "5:00", "5 baje subah"]
)
def test_an_hour_without_morning_or_evening_is_asked_never_guessed(time_text):
    with pytest.raises(TaskTimeError) as e:
        task_clock(time_text)
    assert "morning or evening" in e.value.question or "what time" in e.value.question


@pytest.mark.parametrize(
    ("time_text", "said", "expected"),
    [
        ("5 baje", "roz subh 5 baje uth kar padhna", time(5)),
        ("5 baje", "सुबह 5 बजे", time(5)),
        ("5 baje", "shaam 5 baje gym", time(17)),
        ("9 baje", "raat 9 baje padhna", time(21)),
        ("12 baje", "raat 12 baje", time(0)),
        ("2 baje", "raat 2 baje tak padhna", time(2)),
        ("5 baje", "5 baje uthna hai roz", time(5)),
        ("6 baje", "subah gym, shaam 6 baje padhai", time(18)),
    ],
)
def test_the_fallback_reads_the_words_it_knows(time_text, said, expected):
    # Used only when Gemini can't be asked.
    assert task_clock(time_text, said) == expected


@pytest.mark.parametrize("said", ["5 baje bill bharna", "tadke 5 baje", "fajr ke baad 5 baje"])
def test_the_fallback_asks_when_it_does_not_know_the_word(said):
    with pytest.raises(TaskTimeError):
        task_clock("5 baje", said)


def test_resolve_due_takes_a_24_hour_time_and_asks_on_a_bare_hour():
    now = datetime(2026, 12, 23, 16, 0, tzinfo=IST)
    due = resolve_due("kal", "05:00", now)
    assert due is not None and due.at == datetime(2026, 12, 24, 5, 0, tzinfo=IST)
    with pytest.raises(TaskTimeError):
        resolve_due("kal", "5 baje", now)


def test_the_fallback_parser_reads_subh_as_morning():
    command = parse_task_command("roz subh 5 baje uth kar padhna yaad dila dena")
    assert command is not None
    assert (command.kind, command.task_kind, command.time) == ("add", TaskKind.HABIT, "5 am")
    assert "subh" not in (command.title or "").lower()


def test_gemini_form_time_is_used_and_kept_out_of_the_title():
    form = parse_reply(
        '{"action": "add_task", "task": "Subh 5 baje uth kar padhna", "task_kind": "habit",'
        ' "time": "05:00", "time_clue": "subh"}'
    )
    command = from_understanding(form, ["roz subh 5 baje uth kar padhna hai"]).payload
    assert command.title == "Uth kar padhna"
    assert task_clock(command.time, command.said) == time(5)


def test_a_bare_hour_from_gemini_is_asked_even_if_the_words_look_clear():
    # Gemini is the one that reads meaning; the code never second-guesses it with a list.
    form = parse_reply(
        '{"action": "add_task", "task": "padhna", "task_kind": "habit", "time": "5 baje"}'
    )
    command = from_understanding(form, ["roz subh 5 baje padhna hai"]).payload
    with pytest.raises(TaskTimeError):
        task_clock(command.time, command.said)


# --- adding, asking and changing -------------------------------------------------------------


async def test_a_morning_habit_said_as_subh_rings_in_the_morning(test_session, in_india):
    context = await carry_out_task(
        TaskCommand(
            kind="add",
            title="Uth kar padhna",
            time="05:00",
            task_kind=TaskKind.HABIT,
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
        TaskCommand(kind="reschedule", title="gym", time="07:00"),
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


# --- a habit noticed with an unclear time is asked about later -------------------------------


async def test_a_noticed_habit_with_an_unclear_time_is_asked_about_once(test_session, in_india):
    from app.services.task_extractor import ExtractionContext, TaskExtractor
    from app.services.task_lifecycle import follow_up_context

    user_id = str(in_india.id)
    [habit] = await TaskExtractor.create_tasks_from_extraction(
        user_id,
        [{"title": "Padhna", "kind": "habit", "time": "8 baje"}],
        test_session,
        context=ExtractionContext(now=datetime.now(IST), timezone="Asia/Kolkata"),
    )
    assert habit.remind_time is None  # no reminder beats one 12 hours off
    first = await follow_up_context(user_id, test_session, "Asia/Kolkata")
    assert first is not None and '"Padhna" was just added without a reminder time' in first
    again = await follow_up_context(user_id, test_session, "Asia/Kolkata")
    assert again is None or "Padhna" not in again


async def test_a_habit_asked_about_in_the_reply_is_not_asked_again(test_session, in_india):
    from app.services.task_lifecycle import follow_up_context

    user_id = str(in_india.id)
    await carry_out_task(
        TaskCommand(kind="add", title="Padhna", task_kind=TaskKind.HABIT),
        user_id,
        test_session,
        "Asia/Kolkata",
    )
    context = await follow_up_context(user_id, test_session, "Asia/Kolkata")
    assert context is None or "Padhna" not in context


# --- Gemini must show where morning or evening came from --------------------------------------


@pytest.mark.parametrize(
    ("value", "clue", "said", "expected"),
    [
        ("05:00", "tadke", "roz tadke 5 baje uthna", "05:00"),
        ("21:00", "dinner ke baad", "roz Dinner ke  baad 9 baje walk", "21:00"),
        ("06:00", "সকালে", "রোজ সকালে ৬টায় হাঁটতে যাব", "06:00"),
        ("17:00", None, "kal 17:00 pe call", "17:00"),
        ("06:00", None, "roz 6 baje gym jaana hai", "6 baje"),
        ("06:00", "gym", "roz 6 baje gym jaana hai", "06:00"),
        ("08:00", "subah", "kal 8 baje bill bharna", "8 baje"),
        ("14:30", "", "kal 2:30 baje dawai", "2:30 baje"),
        ("00:00", None, "raat ko yaad dilana", "12 baje"),
        ("6 pm", None, "6 pm", "6 pm"),
        (None, None, "kuch bhi", None),
    ],
)
def test_a_time_is_kept_only_with_a_clue_from_their_words(value, clue, said, expected):
    from app.services.request_understanding import checked_time

    assert checked_time(value, clue, said) == expected


def test_a_made_up_clue_turns_the_time_into_a_question():
    form = parse_reply(
        '{"action": "add_task", "task": "bill bharna", "date": "2026-12-24", "time": "08:00",'
        ' "time_clue": "subah"}'
    )
    command = from_understanding(form, ["kal 8 baje bill bharna yaad dila dena"]).payload
    assert command.time == "8 baje"
    with pytest.raises(TaskTimeError):
        task_clock(command.time, command.said)


def test_an_alarm_without_a_clue_asks_morning_or_evening():
    form = parse_reply('{"action": "set_alarm", "time": "06:00"}')
    command = from_understanding(form, ["6 baje ka alarm laga do"]).payload
    assert command.kind == "needs_detail" and "AM or PM" in command.question
    clear = from_understanding(
        parse_reply('{"action": "set_alarm", "time": "06:00", "time_clue": "tadke"}'),
        ["tadke 6 baje ka alarm laga do"],
    ).payload
    assert clear.kind == "set_alarm" and clear.parameters == {"hour": 6, "minute": 0}


def test_a_meeting_takes_a_zero_padded_24_hour_time():
    from app.services.meeting_time import resolve_meeting_time

    assert resolve_meeting_time("08:30") == time(8, 30)
    assert resolve_meeting_time("8:30 am") == time(8, 30)


async def test_a_noticed_task_time_without_a_clue_is_not_guessed(test_session, in_india):
    from app.services.task_extractor import ExtractionContext, TaskExtractor

    created = await TaskExtractor.create_tasks_from_extraction(
        str(in_india.id),
        [
            {"title": "Gym", "kind": "habit", "time": "06:00", "time_clue": None},
            {"title": "Yoga", "kind": "habit", "time": "05:00", "time_clue": "bhor"},
        ],
        test_session,
        context=ExtractionContext(
            now=datetime.now(IST),
            timezone="Asia/Kolkata",
            said="roz 6 baje gym aur bhor mein 5 baje yoga karna hai",
        ),
    )
    by_title = {t.title: t.remind_time for t in created}
    assert by_title == {"Gym": None, "Yoga": "05:00"}
