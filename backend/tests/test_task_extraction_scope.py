"""Only things the user must do later become tasks.

Commands Raghvi carries out at once ("Send HI to Aadarsh on WhatsApp", "check my
email") and questions used to be saved as tasks, filling the list with junk.
"""

from unittest.mock import AsyncMock, patch

import pytest
from httpx import AsyncClient

import app.services.turn_requests as turn_requests
from app.models.task import Task, TaskStatus
from app.services.device_commands import DeviceCommand
from app.services.task_extractor import TaskExtractor
from app.services.turn_requests import TurnRequest, carry_out
from tests.test_memory_commands import live_stubs  # noqa: F401 (fixture)

# ---------------------------------------------------------------------------
# A command carried out this turn is marked handled
# ---------------------------------------------------------------------------


async def test_a_carried_out_command_is_handled(test_session, user) -> None:
    timer = DeviceCommand(kind="set_timer", parameters={"seconds": 300}, summary="5 min")
    outcome = await carry_out(
        TurnRequest("device", timer), "5 minute ka timer laga do", str(user.id), test_session, "UTC"
    )
    assert outcome.handled is True


async def test_plain_chat_is_not_handled(test_session, user) -> None:
    outcome = await carry_out(
        TurnRequest("none"), "Kal bill bharna hai", str(user.id), test_session, "UTC"
    )
    assert outcome.handled is False


# ---------------------------------------------------------------------------
# Live chat: a handled command queues no task extraction
# ---------------------------------------------------------------------------


@pytest.fixture
def understood_as(monkeypatch):
    def _set(request: TurnRequest) -> None:
        async def _understand(*args, **kwargs):
            return request

        monkeypatch.setattr(turn_requests, "understand_turn", _understand)

    return _set


async def test_live_command_is_not_saved_as_a_task(
    client: AsyncClient,
    auth_headers: dict,
    live_stubs: list[str],  # noqa: F811
    understood_as,
) -> None:
    understood_as(
        TurnRequest("device", DeviceCommand(kind="set_timer", parameters={"seconds": 300}))
    )
    resp = await client.post(
        "/chat/live-gemini-voice",
        json={"message": "5 minute ka timer laga do"},
        headers=auth_headers,
    )
    assert resp.status_code == 200, resp.text
    assert live_stubs == ["extract_turn facts=True tasks=False"]


async def test_live_plain_message_still_looks_for_tasks(
    client: AsyncClient,
    auth_headers: dict,
    live_stubs: list[str],  # noqa: F811
    understood_as,
) -> None:
    understood_as(TurnRequest("none"))
    resp = await client.post(
        "/chat/live-gemini-voice",
        json={"message": "Kal electricity bill bharna hai"},
        headers=auth_headers,
    )
    assert resp.status_code == 200, resp.text
    assert live_stubs == ["extract_turn facts=True tasks=True"]


async def test_streamed_command_is_not_saved_as_a_task(
    client: AsyncClient,
    auth_headers: dict,
    live_stubs: list[str],  # noqa: F811
    understood_as,
) -> None:
    understood_as(
        TurnRequest("device", DeviceCommand(kind="set_timer", parameters={"seconds": 300}))
    )
    resp = await client.post(
        "/chat/live-gemini-voice/stream",
        json={"message": "5 minute ka timer laga do"},
        headers=auth_headers,
    )
    assert resp.status_code == 200, resp.text
    assert live_stubs == ["extract_turn facts=True tasks=False"]


# ---------------------------------------------------------------------------
# The extractor itself
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "message",
    [
        "Kya mere WhatsApp par koi naya message aaya hai?",
        "What's on my calendar tomorrow?",
        "kal kitne baje meeting hai ?",
    ],
)
async def test_questions_never_reach_the_model(message: str) -> None:
    with patch("app.services.task_extractor.AIClient") as ai:
        ai.return_value.send_message = AsyncMock(
            return_value=('{"tasks": [{"title": "x"}]}', 1, "m")
        )
        assert await TaskExtractor.extract_tasks(message) == []
        ai.return_value.send_message.assert_not_called()


def test_prompt_rules_out_commands_raghvi_does_itself() -> None:
    from datetime import UTC, datetime

    from app.services.task_extractor import ExtractionContext

    prompt = TaskExtractor.build_prompt(
        "Kal bill bharna hai", ExtractionContext(now=datetime(2026, 12, 22, 9, tzinfo=UTC))
    )
    for example in (
        "Check WhatsApp messages",
        "Check email for interview replies",
        "Padh kar batao kya hai",
        "Send HI message to Aadarsh on WhatsApp",
    ):
        assert f'"{example}" -> no task' in prompt
    assert 'LATEST message: "Kal bill bharna hai"' in prompt
    assert "Today is 2026-12-22 (Tuesday)" in prompt


async def test_same_task_is_not_added_twice(test_session, user) -> None:
    user_id = str(user.id)
    test_session.add(Task(user_id=user_id, title="Electricity bill bharna"))
    await test_session.commit()

    created = await TaskExtractor.create_tasks_from_extraction(
        user_id=user_id,
        extracted_tasks=[
            {"title": "electricity  bill BHARNA"},
            {"title": "Gym jaana"},
            {"title": "Gym jaana"},
        ],
        session=test_session,
    )
    assert [t.title for t in created] == ["Gym jaana"]


async def test_a_done_task_can_be_added_again(test_session, user) -> None:
    user_id = str(user.id)
    test_session.add(Task(user_id=user_id, title="Gym jaana", status=TaskStatus.COMPLETED))
    await test_session.commit()

    created = await TaskExtractor.create_tasks_from_extraction(
        user_id=user_id, extracted_tasks=[{"title": "Gym jaana"}], session=test_session
    )
    assert [t.title for t in created] == ["Gym jaana"]


async def test_streamed_plain_message_still_looks_for_tasks(
    client: AsyncClient,
    auth_headers: dict,
    live_stubs: list[str],  # noqa: F811
    understood_as,
) -> None:
    # Guards the test above: the stream does reach the point where it queues jobs.
    understood_as(TurnRequest("none"))
    resp = await client.post(
        "/chat/live-gemini-voice/stream",
        json={"message": "Kal electricity bill bharna hai"},
        headers=auth_headers,
    )
    assert resp.status_code == 200, resp.text
    assert live_stubs == ["extract_turn facts=True tasks=True"]
