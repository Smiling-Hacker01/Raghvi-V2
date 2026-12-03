"""Tests for the durable background-job queue."""

from sqlalchemy import select

from app.models.background_job import BackgroundJob
from app.services.background_jobs import HANDLERS, JobQueue


async def _only_job(session) -> BackgroundJob:
    return (await session.scalars(select(BackgroundJob))).first()


async def test_enqueue_creates_a_pending_job(test_session):
    job = await JobQueue.enqueue(
        test_session, "extract_memories", {"user_id": "u1", "message": "hi"}
    )
    await test_session.commit()
    assert job.status == "pending"
    assert job.user_id == "u1"
    assert job.attempts == 0


async def test_process_runs_handler_and_marks_done(test_session, monkeypatch):
    ran = {}

    async def fake(payload, session):
        ran["payload"] = payload

    monkeypatch.setitem(HANDLERS, "test_ok", fake)
    await JobQueue.enqueue(test_session, "test_ok", {"user_id": "u1", "x": 1})
    await test_session.commit()

    completed = await JobQueue.process_pending(test_session)

    assert completed == 1
    assert ran["payload"]["x"] == 1
    job = await _only_job(test_session)
    assert job.status == "done"
    assert job.attempts == 1


async def test_process_retries_then_marks_failed(test_session, monkeypatch):
    async def boom(payload, session):
        raise RuntimeError("nope")

    monkeypatch.setitem(HANDLERS, "test_fail", boom)
    await JobQueue.enqueue(test_session, "test_fail", {}, max_attempts=2)
    await test_session.commit()

    await JobQueue.process_pending(test_session)  # attempt 1 -> back to pending
    job = await _only_job(test_session)
    assert job.status == "pending"
    assert job.attempts == 1

    await JobQueue.process_pending(test_session)  # attempt 2 -> failed (max reached)
    await test_session.refresh(job)
    assert job.status == "failed"
    assert job.attempts == 2
    assert "nope" in (job.last_error or "")


async def test_unknown_job_type_is_marked_failed(test_session):
    await JobQueue.enqueue(test_session, "does-not-exist", {}, max_attempts=1)
    await test_session.commit()

    await JobQueue.process_pending(test_session)

    job = await _only_job(test_session)
    assert job.status == "failed"
