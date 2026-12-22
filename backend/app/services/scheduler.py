"""Background scheduler for Raghvi's proactive jobs.

Runs in-process via APScheduler, started from the FastAPI lifespan. It drives the
work that previously had no trigger: dispatching due reminders and expiring
subscriptions. Each job core takes a session so it can be unit-tested directly.
"""

import logging
from datetime import UTC, datetime

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.session import async_session_maker
from app.models.connected_account import ConnectedAccount
from app.models.user import User
from app.services.background_jobs import JobQueue
from app.services.briefing_service import BriefingService
from app.services.connected_account_service import ConnectedAccountService
from app.services.notification_service import NotificationService
from app.services.push import PushMessage, PushService
from app.services.reminder_service import ReminderService
from app.services.subscription_service import SubscriptionService

logger = logging.getLogger(__name__)

REMINDER_JOB_ID = "due_reminders"
SUBSCRIPTION_JOB_ID = "subscription_expiry"
BRIEFING_JOB_ID = "daily_briefings"
EMAIL_SYNC_JOB_ID = "email_sync"
BACKGROUND_JOBS_JOB_ID = "background_jobs"
TASK_DAY_JOB_ID = "task_day_close"

_scheduler: AsyncIOScheduler | None = None


async def run_due_reminders(session: AsyncSession) -> int:
    """Dispatch every reminder that is now due and mark it sent."""
    due = await ReminderService.get_pending_reminders(session)
    for reminder in due:
        await NotificationService.deliver_reminder(reminder, session)
        await ReminderService.mark_reminder_sent(reminder, session)
    if due:
        logger.info(f"Dispatched {len(due)} due reminder(s)")
    return len(due)


async def run_subscription_expiry(session: AsyncSession) -> int:
    """Deactivate subscriptions whose billing period has ended."""
    return await SubscriptionService.check_and_expire_subscriptions(session)


async def run_daily_briefings(session: AsyncSession, now: datetime | None = None) -> int:
    """Push the morning briefing to each user whose morning time (in their own timezone)
    has come and who hasn't had today's yet. Runs every few minutes, so a briefing the
    server missed while asleep still goes out, up to a few hours late."""
    from app.services import briefing_service

    now = now or datetime.now(UTC)
    users = (await session.scalars(select(User))).all()
    sent = 0
    for user in users:
        prefs = user.preferences or {}
        local = BriefingService.local_now(user, now)
        if not briefing_service.is_due(prefs, local):
            continue
        # A premium feature (paid or in the free trial), like the in-app briefing.
        if not await SubscriptionService.has_premium_access(user, session):
            continue
        try:
            briefing = await BriefingService.get_daily_briefing(user, session, now)
            message = PushMessage(
                title=briefing.greeting,
                body=briefing.summary,
                data={"type": "briefing"},
            )
            delivered = await PushService.send_to_user(str(user.id), message, session)
        except Exception:
            logger.exception(f"Daily briefing failed for user {user.id}")
            continue
        # Once a day either way: the chat shows it too, and a phone with no registered
        # device would otherwise be retried all morning.
        await BriefingService.mark(user, "briefing_last_sent", local.date().isoformat(), session)
        if delivered:
            sent += 1
        else:
            logger.info(f"Daily briefing for user {user.id} not delivered by push")
    if sent:
        logger.info(f"Pushed {sent} daily briefing(s)")
    return sent


async def run_email_sync(session: AsyncSession, limit: int = 15) -> int:
    """Poll every user's active email accounts so Raghvi stays current automatically."""
    user_ids = (
        await session.scalars(
            select(ConnectedAccount.user_id)
            .where(
                ConnectedAccount.account_type == "email",
                ConnectedAccount.is_active,
                ConnectedAccount.needs_reauth.is_(False),
            )
            .distinct()
        )
    ).all()
    total = 0
    for user_id in user_ids:
        try:
            results = await ConnectedAccountService.sync_all_accounts(
                user_id=str(user_id), session=session, limit=limit
            )
            total += sum(r.synced_count for r in results)
            for r in results:
                if r.status == "error":
                    logger.warning(f"email sync failed for account {r.account_id}")
        except Exception as e:
            logger.error(f"email sync failed for user {user_id}: {type(e).__name__}: {e}")
    if total:
        logger.info(f"Auto-synced {total} new email(s) across {len(user_ids)} user(s)")
    return total


async def _due_reminders_job() -> None:
    async with async_session_maker() as session:
        try:
            await run_due_reminders(session)
        except Exception as e:
            logger.error(f"due_reminders job failed: {type(e).__name__}: {e}")


async def _subscription_expiry_job() -> None:
    async with async_session_maker() as session:
        try:
            count = await run_subscription_expiry(session)
            if count:
                logger.info(f"Expired {count} subscription(s)")
        except Exception as e:
            logger.error(f"subscription_expiry job failed: {type(e).__name__}: {e}")


async def _daily_briefings_job() -> None:
    async with async_session_maker() as session:
        try:
            await run_daily_briefings(session)
        except Exception as e:
            logger.error(f"daily_briefings job failed: {type(e).__name__}: {e}")


async def _task_day_job() -> None:
    """Fail one-off tasks whose day ended, write missed habit days, set habit reminders."""
    from app.services.task_lifecycle import close_days

    async with async_session_maker() as session:
        try:
            await close_days(session)
        except Exception as e:
            logger.error(f"task_day_close job failed: {type(e).__name__}: {e}")


async def _email_sync_job() -> None:
    async with async_session_maker() as session:
        try:
            await run_email_sync(session)
        except Exception as e:
            logger.error(f"email_sync job failed: {type(e).__name__}: {e}")


async def run_background_jobs(session: AsyncSession) -> int:
    """Process the durable background-job queue (extraction, retries)."""
    return await JobQueue.process_pending(session)


async def _background_jobs_job() -> None:
    async with async_session_maker() as session:
        try:
            await run_background_jobs(session)
        except Exception as e:
            logger.error(f"background_jobs job failed: {type(e).__name__}: {e}")


def start_scheduler() -> AsyncIOScheduler:
    """Start the scheduler and register jobs. Idempotent."""
    global _scheduler
    if _scheduler is not None and _scheduler.running:
        return _scheduler

    settings = get_settings()
    scheduler = AsyncIOScheduler(timezone="UTC")
    scheduler.add_job(
        _due_reminders_job,
        "interval",
        seconds=settings.reminder_sweep_seconds,
        id=REMINDER_JOB_ID,
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_job(
        _subscription_expiry_job,
        "cron",
        hour=0,
        minute=5,
        id=SUBSCRIPTION_JOB_ID,
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_job(
        _daily_briefings_job,
        "interval",
        seconds=settings.briefing_sweep_seconds,
        id=BRIEFING_JOB_ID,
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_job(
        _task_day_job,
        "interval",
        seconds=settings.task_day_sweep_seconds,
        id=TASK_DAY_JOB_ID,
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_job(
        _email_sync_job,
        "interval",
        seconds=settings.email_sync_seconds,
        id=EMAIL_SYNC_JOB_ID,
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_job(
        _background_jobs_job,
        "interval",
        seconds=settings.background_job_sweep_seconds,
        id=BACKGROUND_JOBS_JOB_ID,
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    scheduler.start()
    _scheduler = scheduler
    logger.info("Background scheduler started")
    return scheduler


def shutdown_scheduler() -> None:
    """Stop the scheduler if running."""
    global _scheduler
    if _scheduler is not None and _scheduler.running:
        _scheduler.shutdown(wait=False)
        logger.info("Background scheduler stopped")
    _scheduler = None
