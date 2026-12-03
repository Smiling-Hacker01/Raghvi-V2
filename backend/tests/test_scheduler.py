"""Tests for the background scheduler job cores and lifecycle."""

from datetime import UTC, datetime, timedelta

from app.models.reminder import Reminder
from app.models.subscription import UserSubscription
from app.models.task import Task, TaskStatus
from app.services.scheduler import (
    BACKGROUND_JOBS_JOB_ID,
    BRIEFING_JOB_ID,
    EMAIL_SYNC_JOB_ID,
    REMINDER_JOB_ID,
    SUBSCRIPTION_JOB_ID,
    run_due_reminders,
    run_subscription_expiry,
    shutdown_scheduler,
    start_scheduler,
)


def _naive_now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


async def test_run_due_reminders_dispatches_and_marks_sent(test_session, user):
    past = _naive_now() - timedelta(hours=1)
    task = Task(
        user_id=str(user.id), title="Pay the bill", due_date=past, status=TaskStatus.PENDING
    )
    test_session.add(task)
    await test_session.flush()
    reminder = Reminder(task_id=task.id, user_id=str(user.id), reminder_time=past, sent=False)
    test_session.add(reminder)
    await test_session.commit()

    dispatched = await run_due_reminders(test_session)

    assert dispatched == 1
    await test_session.refresh(reminder)
    assert reminder.sent is True
    assert reminder.sent_at is not None


async def test_run_due_reminders_skips_future_and_completed(test_session, user):
    now = _naive_now()
    future_task = Task(user_id=str(user.id), title="later", due_date=now + timedelta(hours=2))
    done_task = Task(
        user_id=str(user.id),
        title="done",
        due_date=now - timedelta(hours=1),
        status=TaskStatus.COMPLETED,
    )
    test_session.add_all([future_task, done_task])
    await test_session.flush()
    test_session.add_all(
        [
            Reminder(
                task_id=future_task.id,
                user_id=str(user.id),
                reminder_time=now + timedelta(hours=2),
                sent=False,
            ),
            Reminder(
                task_id=done_task.id,
                user_id=str(user.id),
                reminder_time=now - timedelta(hours=1),
                sent=False,
            ),
        ]
    )
    await test_session.commit()

    assert await run_due_reminders(test_session) == 0


async def test_run_subscription_expiry_deactivates_expired(test_session, user):
    now = _naive_now()
    sub = UserSubscription(
        user_id=str(user.id),
        plan_id="pro",
        is_active=True,
        started_at=now - timedelta(days=40),
        expires_at=now - timedelta(days=1),
    )
    test_session.add(sub)
    await test_session.commit()

    expired = await run_subscription_expiry(test_session)

    assert expired == 1
    await test_session.refresh(sub)
    assert sub.is_active is False


async def test_run_subscription_expiry_keeps_active(test_session, user):
    now = _naive_now()
    sub = UserSubscription(
        user_id=str(user.id),
        plan_id="pro",
        is_active=True,
        started_at=now,
        expires_at=now + timedelta(days=15),
    )
    test_session.add(sub)
    await test_session.commit()

    assert await run_subscription_expiry(test_session) == 0
    await test_session.refresh(sub)
    assert sub.is_active is True


async def test_scheduler_start_registers_jobs_and_is_idempotent():
    try:
        scheduler = start_scheduler()
        assert scheduler.running
        assert scheduler.get_job(REMINDER_JOB_ID) is not None
        assert scheduler.get_job(SUBSCRIPTION_JOB_ID) is not None
        assert scheduler.get_job(BRIEFING_JOB_ID) is not None
        assert scheduler.get_job(EMAIL_SYNC_JOB_ID) is not None
        assert scheduler.get_job(BACKGROUND_JOBS_JOB_ID) is not None
        assert start_scheduler() is scheduler
    finally:
        shutdown_scheduler()
