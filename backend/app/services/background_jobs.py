"""Durable background-job queue: enqueue deferred work and process it with retries.

Replaces fire-and-forget asyncio tasks, so work (memory/task extraction) survives
restarts and failures are retried and recorded instead of lost.
"""

import logging
from collections.abc import Awaitable, Callable
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.background_job import BackgroundJob

logger = logging.getLogger(__name__)

Handler = Callable[[dict[str, Any], AsyncSession], Awaitable[None]]


async def _handle_extract_memories(payload: dict[str, Any], session: AsyncSession) -> None:
    from app.services.memory.extractor import MemoryExtractor

    await MemoryExtractor.extract_and_save_memories(
        user_id=payload["user_id"], message=payload["message"], session=session
    )


async def _handle_extract_tasks(payload: dict[str, Any], session: AsyncSession) -> None:
    from app.services.task_extractor import TaskExtractor

    await TaskExtractor.process_message(payload["user_id"], payload["message"], session)


async def _handle_extract_turn(payload: dict[str, Any], session: AsyncSession) -> None:
    """Memories and tasks from one message, in one model call (see enqueue_extraction)."""
    from app.services.memory.extractor import MemoryExtractor
    from app.services.task_extractor import TaskExtractor

    user_id, message = payload["user_id"], payload["message"]
    if payload.get("tasks", True):
        await TaskExtractor.process_message(
            user_id, message, session, with_facts=payload.get("facts", True)
        )
    elif payload.get("facts", True):
        await MemoryExtractor.extract_and_save_memories(
            user_id=user_id, message=message, session=session
        )


# extract_memories / extract_tasks: jobs queued before they were merged into extract_turn.
HANDLERS: dict[str, Handler] = {
    "extract_memories": _handle_extract_memories,
    "extract_tasks": _handle_extract_tasks,
    "extract_turn": _handle_extract_turn,
}


async def enqueue_extraction(
    session: AsyncSession, user_id: str, message: str, facts: bool, tasks: bool
) -> None:
    """Queue what is still to be learnt from a chat message, as one job. ``facts`` is off
    when an explicit remember/forget was just carried out; ``tasks`` is off when Raghvi
    already acted on the request. The caller commits."""
    if not (facts or tasks):
        return
    await JobQueue.enqueue(
        session,
        "extract_turn",
        {"user_id": str(user_id), "message": message, "facts": facts, "tasks": tasks},
    )


class JobQueue:
    """Enqueue and process durable background jobs."""

    @staticmethod
    async def enqueue(
        session: AsyncSession,
        job_type: str,
        payload: dict[str, Any],
        max_attempts: int = 3,
    ) -> BackgroundJob:
        """Add a pending job. The caller commits (jobs ride the request's transaction)."""
        user_id = payload.get("user_id")
        job = BackgroundJob(
            job_type=job_type,
            payload=payload,
            max_attempts=max_attempts,
            user_id=str(user_id) if user_id is not None else None,
        )
        session.add(job)
        await session.flush()
        return job

    @staticmethod
    async def process_pending(session: AsyncSession, limit: int = 20) -> int:
        """Run pending jobs; return how many completed. Failures retry until max_attempts."""
        job_ids = (
            await session.scalars(
                select(BackgroundJob.id).where(BackgroundJob.status == "pending").limit(limit)
            )
        ).all()

        completed = 0
        for job_id in job_ids:
            # Persist the attempt first so it is not lost if the handler crashes.
            job = await session.get(BackgroundJob, job_id)
            job.status = "running"
            job.attempts += 1
            await session.commit()

            handler = HANDLERS.get(job.job_type)
            try:
                if handler is None:
                    raise ValueError(f"No handler registered for job_type '{job.job_type}'")
                await handler(job.payload, session)
                job.status = "done"
                job.last_error = None
                await session.commit()
                completed += 1
            except Exception as e:
                await session.rollback()
                job = await session.get(BackgroundJob, job_id)
                job.last_error = str(e)[:1000]
                job.status = "failed" if job.attempts >= job.max_attempts else "pending"
                await session.commit()
                logger.warning(
                    f"Background job {job_id} ({job.job_type}) attempt {job.attempts} failed: "
                    f"{type(e).__name__}: {str(e)[:120]}"
                )

        return completed
