"""Memories and tasks are learnt from a message in one model call, not two."""

from unittest.mock import AsyncMock, patch

from sqlalchemy import select

from app.models.background_job import BackgroundJob
from app.models.task import Task, TaskStatus
from app.services.background_jobs import HANDLERS, enqueue_extraction
from app.services.memory.service import MemoryService


def _model(reply: str):
    """Patch the model both extractors use; returns (patcher, send_message mock)."""
    patcher = patch("app.services.task_extractor.AIClient")
    send = AsyncMock(return_value=(reply, 1, "m"))
    patcher.start().return_value.send_message = send
    return patcher, send


async def _memories(session, user_id):
    return [m.content for m in await MemoryService.get_approved_memories(user_id, session=session)]


async def test_one_call_saves_facts_and_tasks(test_session, user):
    user_id = str(user.id)
    patcher, send = _model(
        '{"tasks": [{"title": "flat dhoondhna hai", "priority": "medium", "date": null,'
        ' "time": null}],'
        ' "completed": [], "facts": ["Lives in Pune", "Works at Flipkart"]}'
    )
    try:
        await HANDLERS["extract_turn"](
            {
                "user_id": user_id,
                "message": "Main Pune shift ho gaya, Flipkart join kiya, flat dhoondhna hai",
                "facts": True,
                "tasks": True,
            },
            test_session,
        )
    finally:
        patcher.stop()

    assert send.await_count == 1
    prompt = send.call_args.kwargs["messages"][0]["content"]
    assert "FACTS:" in prompt and '"facts"' in prompt
    assert sorted(await _memories(test_session, user_id)) == ["Lives in Pune", "Works at Flipkart"]
    tasks = (await test_session.scalars(select(Task).where(Task.user_id == user_id))).all()
    assert [t.title for t in tasks] == ["Flat dhoondhna"]


async def test_a_question_can_hold_a_fact_but_not_a_task(test_session, user):
    user_id = str(user.id)
    patcher, send = _model(
        '{"tasks": [{"title": "Find cafes"}], "completed": [], "facts": ["Lives in Pune"]}'
    )
    try:
        await HANDLERS["extract_turn"](
            {
                "user_id": user_id,
                "message": "I live in Pune, any good cafes nearby?",
                "facts": True,
                "tasks": True,
            },
            test_session,
        )
    finally:
        patcher.stop()
    assert send.await_count == 1
    assert await _memories(test_session, user_id) == ["Lives in Pune"]
    assert (await test_session.scalars(select(Task))).all() == []


async def test_without_facts_the_call_asks_only_for_tasks(test_session, user):
    # An explicit "yaad rakhna" was already saved this turn.
    user_id = str(user.id)
    patcher, send = _model('{"tasks": [], "completed": [], "facts": ["Should not be saved"]}')
    try:
        await HANDLERS["extract_turn"](
            {
                "user_id": user_id,
                "message": "Kal bill bharna hai yaar",
                "facts": False,
                "tasks": True,
            },
            test_session,
        )
    finally:
        patcher.stop()
    assert "FACTS:" not in send.call_args.kwargs["messages"][0]["content"]
    assert await _memories(test_session, user_id) == []


async def test_without_tasks_only_memories_are_extracted(test_session, user):
    # Raghvi already acted on the request: no task, but the fact is still learnt.
    user_id = str(user.id)
    test_session.add(Task(user_id=user_id, title="Gym"))
    await test_session.commit()
    client = AsyncMock()
    client.send_message = AsyncMock(return_value=('["Has a sister named Asha"]', 1, "m"))
    with patch("app.services.memory.extractor.get_ai_client", return_value=client):
        await HANDLERS["extract_turn"](
            {
                "user_id": user_id,
                "message": "Meri behen Asha ko WhatsApp par hi bol do",
                "facts": True,
                "tasks": False,
            },
            test_session,
        )
    assert client.send_message.await_count == 1
    assert await _memories(test_session, user_id) == ["Has a sister named Asha"]
    [gym] = (await test_session.scalars(select(Task))).all()
    assert gym.status == TaskStatus.PENDING


async def test_small_talk_makes_no_model_call(test_session, user):
    patcher, send = _model('{"tasks": [], "completed": [], "facts": []}')
    try:
        for message in ("ok", "Acha!", "thank you", "hmm"):
            await HANDLERS["extract_turn"](
                {"user_id": str(user.id), "message": message, "facts": True, "tasks": True},
                test_session,
            )
    finally:
        patcher.stop()
    assert send.await_count == 0


async def test_a_short_fact_is_still_learnt(test_session, user):
    patcher, send = _model('{"tasks": [], "completed": [], "facts": ["Is vegan"]}')
    try:
        await HANDLERS["extract_turn"](
            {"user_id": str(user.id), "message": "I'm vegan", "facts": True, "tasks": True},
            test_session,
        )
    finally:
        patcher.stop()
    assert send.await_count == 1
    assert await _memories(test_session, str(user.id)) == ["Is vegan"]


async def test_one_job_per_message_and_none_when_nothing_is_left(test_session, user):
    await enqueue_extraction(test_session, str(user.id), "Kal gym", facts=True, tasks=True)
    await enqueue_extraction(test_session, str(user.id), "remember x", facts=False, tasks=False)
    jobs = (await test_session.scalars(select(BackgroundJob))).all()
    assert [(j.job_type, j.payload["facts"], j.payload["tasks"]) for j in jobs] == [
        ("extract_turn", True, True)
    ]


def test_jobs_queued_before_the_change_still_run():
    assert {"extract_memories", "extract_tasks", "extract_turn"} <= HANDLERS.keys()
