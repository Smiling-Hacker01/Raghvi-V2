"""Tasks asked for in chat are carried out before the reply, and noticed tasks land on the
right day, are not added twice, and are ticked off when the user says they're done."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient
from sqlalchemy import select

import app.services.turn_requests as turn_requests
from app.models.reminder import Reminder
from app.models.task import Task, TaskStatus
from app.services.request_understanding import parse_reply
from app.services.task_commands import (
    TaskCommand,
    TaskTimeError,
    best_match,
    carry_out_task,
    parse_task_command,
    resolve_due,
)
from app.services.task_extractor import ExtractionContext, TaskExtractor
from app.services.turn_requests import TurnRequest, carry_out, from_understanding
from tests.test_memory_commands import _StubGemini, live_stubs  # noqa: F401 (fixture)

IST = ZoneInfo("Asia/Kolkata")
NOW = datetime(2026, 12, 22, 10, 0, tzinfo=IST)  # Tuesday, 10 AM

# --- the parsers -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "kind", "title", "date", "time"),
    [
        ("remind me to pay rent on friday", "add", "Pay rent", "friday", None),
        ("Remind me to call mom at 6 pm", "add", "Call mom", None, "6 pm"),
        (
            "kal 5 baje Sahil ko call karna yaad dila dena",
            "add",
            "Sahil ko call karna",
            "kal",
            "5 baje",
        ),
        (
            "mujhe yaad dila dena ki kal subah 7 baje gym jaana hai",
            "add",
            "Gym jaana",
            "kal",
            "7 am",
        ),
        ("task add karo report bhejna", "add", "Report bhejna", None, None),
        ("doodh lana list mein daal do", "add", "Doodh lana", None, None),
        ("add a task to buy milk tomorrow", "add", "Buy milk", "tomorrow", None),
        ("Sahil ko message karne ka reminder laga do", "add", "Sahil ko message karna", None, None),
        ("remember to call mom", "add", "Call mom", None, None),
        (
            "remind me to pay the electricity bill on friday, it's urgent",
            "add",
            "Pay the electricity bill",
            "friday",
            None,
        ),
        ("rent wala task ho gaya", "complete", "Rent", None, None),
        ("mark gym as done", "complete", "Gym", None, None),
        ("task add karo", "needs_detail", None, None, None),
    ],
)
def test_task_requests_are_recognised(text, kind, title, date, time):
    command = parse_task_command(text)
    assert command is not None
    assert (command.kind, command.title, command.date, command.time) == (kind, title, date, time)


@pytest.mark.parametrize(
    ("text", "view_date"),
    [
        ("mere tasks batao", None),
        ("aaj kya kya karna hai", "aaj"),
        ("what's on my to-do list", None),
    ],
)
def test_list_requests_are_recognised(text, view_date):
    assert parse_task_command(text) == TaskCommand(kind="view", view_date=view_date)


@pytest.mark.parametrize(
    "text",
    ["Check WhatsApp messages", "padh kar batao kya hai", "Hi Raghvi how are you", "kya kaam hai"],
)
def test_other_messages_are_not_task_requests(text):
    assert parse_task_command(text) is None


async def test_a_reminder_request_is_not_a_whatsapp_send(test_session, user):
    request = await turn_requests._from_parsers(
        "Sahil ko message karne ka reminder laga do", str(user.id), test_session
    )
    assert request.kind == "task"


# --- when it is due ------------------------------------------------------------------------


def test_a_time_without_a_day_is_the_next_one():
    assert resolve_due(None, "6 pm", NOW).at == datetime(2026, 12, 22, 18, tzinfo=IST)
    # 9 AM has passed today: tomorrow.
    assert resolve_due(None, "9 am", NOW).at == datetime(2026, 12, 23, 9, tzinfo=IST)


def test_a_day_without_a_time_is_that_morning():
    due = resolve_due("kal", None, NOW)
    assert due.at == datetime(2026, 12, 23, 9, tzinfo=IST)
    assert due.has_time is False
    assert due.describe(NOW) == "tomorrow"


def test_a_part_of_the_day_is_not_a_clock_time():
    due = resolve_due("kal", "morning", NOW)
    assert due.at == datetime(2026, 12, 23, 9, tzinfo=IST) and due.has_time is False


def test_due_is_stored_in_utc():
    due = resolve_due("2026-12-23", "5 pm", NOW)
    assert due.utc() == datetime(2026, 12, 23, 11, 30)
    assert due.describe(NOW) == "tomorrow 5 PM"


@pytest.mark.parametrize(("day", "clock"), [(None, "6"), ("2026-12-22", "8 am"), ("someday", None)])
def test_unusable_times_ask_instead_of_guessing(day, clock):
    with pytest.raises(TaskTimeError):
        resolve_due(day, clock, NOW)


# --- carrying it out -----------------------------------------------------------------------


async def _tasks(session, user_id):
    return (await session.scalars(select(Task).where(Task.user_id == user_id))).all()


async def test_adding_a_task_saves_it_with_a_reminder(test_session, user):
    user.preferences = {"timezone": "Asia/Kolkata"}
    await test_session.commit()
    user_id = str(user.id)
    tomorrow = (datetime.now(IST) + timedelta(days=1)).date().isoformat()

    context = await carry_out_task(
        TaskCommand(kind="add", title="Sahil ko call karna", date=tomorrow, time="5 pm"),
        user_id,
        test_session,
        "Asia/Kolkata",
    )

    assert "[TASK: ADDED]" in context
    assert '"Sahil ko call karna"' in context and "tomorrow 5 PM" in context
    [task] = await _tasks(test_session, user_id)
    assert task.auto_extracted is False
    expected = datetime.fromisoformat(f"{tomorrow}T17:00").replace(tzinfo=IST)
    assert task.due_date == expected.astimezone(UTC).replace(tzinfo=None)
    [reminder] = (await test_session.scalars(select(Reminder))).all()
    assert reminder.task_id == task.id and reminder.reminder_time == task.due_date


async def test_adding_a_task_twice_keeps_one(test_session, user):
    user_id = str(user.id)
    test_session.add(Task(user_id=user_id, title="Pay rent"))
    await test_session.commit()
    context = await carry_out_task(
        TaskCommand(kind="add", title="pay  RENT"), user_id, test_session, "UTC"
    )
    assert "[TASK: ALREADY ON THE LIST]" in context
    assert len(await _tasks(test_session, user_id)) == 1


async def test_an_unclear_time_asks_and_adds_nothing(test_session, user):
    context = await carry_out_task(
        TaskCommand(kind="add", title="Gym", time="6"), str(user.id), test_session, "UTC"
    )
    assert "[TASK: NEEDS DETAIL]" in context and "morning or evening" in context
    assert await _tasks(test_session, str(user.id)) == []


async def test_completing_a_task_by_a_word_of_it(test_session, user):
    user_id = str(user.id)
    test_session.add_all(
        [Task(user_id=user_id, title="Pay rent"), Task(user_id=user_id, title="Gym")]
    )
    await test_session.commit()
    context = await carry_out_task(
        TaskCommand(kind="complete", title="रेंट"), user_id, test_session, "UTC"
    )
    assert "[TASK: COMPLETED]" in context and '"Pay rent"' in context
    done = {t.title: t.status for t in await _tasks(test_session, user_id)}
    assert done == {"Pay rent": TaskStatus.COMPLETED, "Gym": TaskStatus.PENDING}


async def test_an_unclear_completion_asks_which(test_session, user):
    user_id = str(user.id)
    test_session.add_all(
        [
            Task(user_id=user_id, title="Pay rent"),
            Task(user_id=user_id, title="Pay electricity bill"),
        ]
    )
    await test_session.commit()
    context = await carry_out_task(
        TaskCommand(kind="complete", title="pay"), user_id, test_session, "UTC"
    )
    assert "[TASK: WHICH ONE?]" in context
    assert all(t.status == TaskStatus.PENDING for t in await _tasks(test_session, user_id))


async def test_completing_an_unknown_task_changes_nothing(test_session, user):
    user_id = str(user.id)
    test_session.add(Task(user_id=user_id, title="Gym"))
    await test_session.commit()
    context = await carry_out_task(
        TaskCommand(kind="complete", title="dentist"), user_id, test_session, "UTC"
    )
    assert "[TASK: NOT FOUND]" in context and '"Gym"' in context


def test_best_match_needs_most_of_the_words():
    tasks = [SimpleNamespace(title="Electricity bill bharna"), SimpleNamespace(title="Gym")]
    assert [t.title for t in best_match("bill wala task", tasks)] == ["Electricity bill bharna"]
    assert best_match("dentist appointment", tasks) == []


async def test_the_list_names_real_tasks_by_day(test_session, user):
    user_id = str(user.id)
    now = datetime.now(UTC).replace(tzinfo=None)
    test_session.add_all(
        [
            Task(user_id=user_id, title="Old bill", due_date=now - timedelta(days=3)),
            Task(user_id=user_id, title="Read a book"),
            Task(user_id=user_id, title="Done thing", status=TaskStatus.COMPLETED),
        ]
    )
    await test_session.commit()
    context = await carry_out_task(TaskCommand(kind="view"), user_id, test_session, "UTC")
    assert "[TASKS: THEIR LIST] (real data, 2 open in all)" in context
    assert "Overdue: Old bill" in context
    assert "No date: Read a book" in context
    assert "Done thing" not in context


# --- understanding and the turn ------------------------------------------------------------


def test_gemini_form_for_a_task_becomes_a_task_request():
    form = parse_reply(
        '{"action": "add_task", "task": "pay rent", "date": "2026-12-25", "time": "10 am",'
        ' "priority": "high"}'
    )
    request = from_understanding(form, ["remind me to pay rent"])
    assert request.kind == "task"
    assert request.payload == TaskCommand(
        kind="add", title="Pay rent", date="2026-12-25", time="10 am", priority="high"
    )
    done = from_understanding(parse_reply('{"action": "complete_task", "task": "rent"}'), [])
    assert done.payload == TaskCommand(kind="complete", title="rent")
    view = from_understanding(parse_reply('{"action": "view_tasks", "date": "2026-12-22"}'), [])
    assert view.payload == TaskCommand(kind="view", view_date="2026-12-22")


async def test_a_task_request_is_handled_before_the_reply(test_session, user):
    outcome = await carry_out(
        TurnRequest("task", TaskCommand(kind="add", title="Buy milk")),
        "add a task to buy milk",
        str(user.id),
        test_session,
        "UTC",
    )
    assert outcome.handled is True
    assert "[TASK: ADDED]" in outcome.context


async def test_live_reply_is_told_what_was_added(
    client: AsyncClient,
    auth_headers: dict,
    live_stubs: list[str],  # noqa: F811
    monkeypatch,
) -> None:
    async def _understand(*args, **kwargs):
        return TurnRequest("task", TaskCommand(kind="add", title="Buy milk"))

    monkeypatch.setattr(turn_requests, "understand_turn", _understand)
    resp = await client.post(
        "/chat/live-gemini-voice", json={"message": "add a task to buy milk"}, headers=auth_headers
    )
    assert resp.status_code == 200, resp.text
    assert '[TASK: ADDED]\nAdded to their list for today: "Buy milk".' in (
        _StubGemini.last_system_prompt
    )
    # Already added: not extracted again in the background.
    assert live_stubs == ["extract_turn facts=True tasks=False"]


# --- noticed tasks (background) ------------------------------------------------------------


def _model_says(reply: str):
    ai = patch("app.services.task_extractor.AIClient")
    mock = ai.start()
    mock.return_value.send_message = AsyncMock(return_value=(reply, 1, "m"))
    return ai


async def test_noticed_task_lands_on_the_users_day(test_session, user):
    user.preferences = {"timezone": "Asia/Kolkata"}
    user_id = str(user.id)
    test_session.add(Task(user_id=user_id, title="Gym"))
    await test_session.commit()
    tomorrow = (datetime.now(IST) + timedelta(days=1)).date().isoformat()
    ai = _model_says(
        '{"tasks": [{"title": "Electricity bill bharna", "priority": "medium",'
        f' "date": "{tomorrow}", "time": null}}, {{"title": "gym"}}], "completed": []}}'
    )
    try:
        created = await TaskExtractor.process_message(
            user_id, "Kal electricity bill bharna hai, aur gym bhi", test_session
        )
        prompt = ai.target.AIClient.return_value.send_message.call_args.kwargs["messages"][0][
            "content"
        ]
    finally:
        ai.stop()

    assert [t.title for t in created] == ["Electricity bill bharna"]  # gym already pending
    expected = datetime.fromisoformat(f"{tomorrow}T09:00").replace(tzinfo=IST)
    assert created[0].due_date == expected.astimezone(UTC).replace(tzinfo=None)
    assert created[0].auto_extracted is True
    assert "- Gym" in prompt and "(Asia/Kolkata)" in prompt


async def test_saying_its_done_ticks_off_only_listed_tasks(test_session, user):
    user_id = str(user.id)
    test_session.add_all(
        [Task(user_id=user_id, title="Pay rent"), Task(user_id=user_id, title="Gym")]
    )
    await test_session.commit()
    ai = _model_says('{"tasks": [], "completed": ["Pay rent", "Something invented"]}')
    try:
        await TaskExtractor.process_message(user_id, "Maine aaj rent bhar diya yaar", test_session)
    finally:
        ai.stop()
    status = {t.title: t.status for t in await _tasks(test_session, user_id)}
    assert status == {"Pay rent": TaskStatus.COMPLETED, "Gym": TaskStatus.PENDING}


async def test_a_broken_model_reply_adds_nothing(test_session, user):
    ai = _model_says("sorry, no json")
    try:
        created = await TaskExtractor.process_message(
            str(user.id), "Kal electricity bill bharna hai", test_session
        )
    finally:
        ai.stop()
    assert created == []


def test_extraction_context_shows_pending_and_conversation():
    prompt = TaskExtractor.build_prompt(
        "haan woh bhi add kar do",
        ExtractionContext(
            now=NOW,
            timezone="Asia/Kolkata",
            conversation=[{"role": "user", "content": "Kal dentist jaana hai"}],
            pending=[SimpleNamespace(title="Gym")],
        ),
    )
    assert "Today is 2026-12-22 (Tuesday); the time is 10:00 AM (Asia/Kolkata)" in prompt
    assert "User: Kal dentist jaana hai" in prompt
    assert "- Gym" in prompt
