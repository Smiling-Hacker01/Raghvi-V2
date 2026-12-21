"""Background scheduler for Raghvi's proactive jobs.

Runs in-process via APScheduler, started from the FastAPI lifespan. It drives the
work that previously had no trigger: dispatching due reminders and expiring
subscriptions. Each job core takes a session so it can be unit-tested directly.
"""

import logging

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


async def run_daily_briefings(session: AsyncSession) -> int:
    """Push a morning briefing to each opted-in user outside their quiet hours."""
    users = (await session.scalars(select(User))).all()
    sent = 0
    for user in users:
        briefing = await BriefingService.get_daily_briefing(user, session)
        if not briefing.opted_in or briefing.is_quiet_hours:
            continue
        message = PushMessage(
            title=briefing.greeting,
            body=briefing.summary,
            data={"type": "briefing"},
        )
        if await PushService.send_to_user(str(user.id), message, session):
            sent += 1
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
        "cron",
        hour=8,
        minute=0,
        id=BRIEFING_JOB_ID,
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
