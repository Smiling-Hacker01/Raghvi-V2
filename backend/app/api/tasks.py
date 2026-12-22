"""Task endpoints."""

import logging
from datetime import UTC
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import get_current_user
from app.db.session import get_db_session
from app.models.task import Task
from app.models.user import User
from app.schemas.task import (
    TaskCreateRequest,
    TaskListResponse,
    TaskResponse,
    TaskStatsResponse,
    TaskUpdateRequest,
)
from app.services.task_service import TaskService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/tasks", tags=["tasks"])

CurrentUser = Annotated[User, Depends(get_current_user)]
DbSession = Annotated[AsyncSession, Depends(get_db_session)]


def _iso(value) -> str | None:
    return value.isoformat() if value else None


def _response_with(task: Task, states: dict) -> TaskResponse:
    state = states.get(task.id)
    return TaskResponse(
        id=str(task.id),
        title=task.title,
        description=task.description,
        status=task.status,
        priority=task.priority,
        created_at=task.created_at.isoformat(),
        updated_at=task.updated_at.isoformat(),
        due_date=_iso(task.due_date),
        completed_at=_iso(task.completed_at),
        tags=task.tags,
        auto_extracted=task.auto_extracted,
        kind=task.kind,
        failed_at=_iso(task.failed_at),
        remind_time=task.remind_time,
        reschedule_count=task.reschedule_count or 0,
        done_today=bool(state and state.done_today),
        streak=state.streak if state else 0,
    )


async def _habit_states(tasks: list[Task], user_id: str, session: AsyncSession) -> dict:
    """Today's check-off and streak for the habits among ``tasks``, in the user's time."""
    from datetime import datetime

    from app.services.calendar_service import timezone_for
    from app.services.meeting_time import get_timezone
    from app.services.task_lifecycle import habit_states

    if not any(t.kind == "habit" for t in tasks):
        return {}
    today = datetime.now(get_timezone(await timezone_for(user_id, session))).date()
    return await habit_states(tasks, today, session)


async def _response(task: Task, session: AsyncSession) -> TaskResponse:
    return _response_with(task, await _habit_states([task], task.user_id, session))


@router.post("", response_model=TaskResponse, status_code=201)
async def create_task(
    request: TaskCreateRequest,
    current_user: CurrentUser,
    session: DbSession,
) -> TaskResponse:
    """Create a new task."""
    try:
        from app.services.calendar_service import user_timezone
        from app.services.task_lifecycle import default_due

        due_date = request.due_date
        if due_date is not None and due_date.tzinfo is not None:
            due_date = due_date.astimezone(UTC).replace(tzinfo=None)
        if due_date is None:
            # Every task has a deadline: a one-off is for today, a goal gets a week.
            due_date = default_due(request.kind, user_timezone(current_user))
        task = await TaskService.create_task(
            user_id=str(current_user.id),
            title=request.title,
            description=request.description,
            priority=request.priority,
            due_date=due_date,
            tags=request.tags,
            session=session,
            kind=request.kind,
            remind_time=request.remind_time,
        )

        await session.commit()

        return await _response(task, session)

    except ValueError as e:
        logger.error(f"Task creation error: {e}")
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(e),
        ) from e
    except Exception as e:
        logger.error(f"Failed to create task: {e}")
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to create task",
        ) from e


@router.get("", response_model=TaskListResponse)
async def list_tasks(
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    current_user: CurrentUser = None,
    session: DbSession = None,
) -> TaskListResponse:
    """Get tasks for current user."""
    try:
        tasks = await TaskService.get_active_tasks(
            user_id=str(current_user.id),
            status=status_filter,
            session=session,
        )
        states = await _habit_states(list(tasks), str(current_user.id), session)

        stats = await TaskService.get_task_stats(
            user_id=str(current_user.id),
            session=session,
        )

        return TaskListResponse(
            tasks=[_response_with(t, states) for t in tasks],
            total=stats["total"],
            pending_count=stats["pending"],
            in_progress_count=stats["in_progress"],
            completed_count=stats["completed"],
            failed_count=stats["failed"],
        )

    except Exception as e:
        logger.error(f"Failed to list tasks: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to load tasks",
        ) from e


@router.patch("/{task_id}", response_model=TaskResponse)
async def update_task(
    task_id: str,
    request: TaskUpdateRequest,
    current_user: CurrentUser,
    session: DbSession,
) -> TaskResponse:
    """Update a task."""
    try:
        task = await TaskService.update_task(
            user_id=str(current_user.id),
            task_id=task_id,
            title=request.title,
            description=request.description,
            status=request.status,
            priority=request.priority,
            due_date=(
                request.due_date.astimezone(UTC).replace(tzinfo=None)
                if request.due_date is not None and request.due_date.tzinfo is not None
                else request.due_date
            ),
            tags=request.tags,
            session=session,
        )

        return await _response(task, session)

    except ValueError as e:
        logger.error(f"Task update error: {e}")
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        ) from e
    except Exception as e:
        logger.error(f"Failed to update task: {e}")
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to update task",
        ) from e


@router.post("/{task_id}/complete", response_model=TaskResponse)
async def complete_task(
    task_id: str,
    current_user: CurrentUser,
    session: DbSession,
) -> TaskResponse:
    """Mark task as completed."""
    try:
        task = await TaskService.complete_task(
            user_id=str(current_user.id),
            task_id=task_id,
            session=session,
        )

        return await _response(task, session)

    except ValueError as e:
        logger.error(f"Task completion error: {e}")
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        ) from e
    except Exception as e:
        logger.error(f"Failed to complete task: {e}")
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to complete task",
        ) from e


@router.delete("/{task_id}", status_code=204)
async def delete_task(
    task_id: str,
    current_user: CurrentUser,
    session: DbSession,
) -> None:
    """Delete a task."""
    try:
        await TaskService.delete_task(
            user_id=str(current_user.id),
            task_id=task_id,
            session=session,
        )

    except ValueError as e:
        logger.error(f"Task deletion error: {e}")
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        ) from e
    except Exception as e:
        logger.error(f"Failed to delete task: {e}")
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to delete task",
        ) from e


@router.get("/stats", response_model=TaskStatsResponse)
async def get_stats(
    current_user: CurrentUser,
    session: DbSession,
) -> TaskStatsResponse:
    """Get task statistics."""
    try:
        stats = await TaskService.get_task_stats(
            user_id=str(current_user.id),
            session=session,
        )
        return TaskStatsResponse(**stats)

    except Exception as e:
        logger.error(f"Failed to get stats: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to load statistics",
        ) from e
