"""PostgreSQL-backed test for the subscription create race-recovery branch.

The IntegrityError recovery path only fires against a real unique constraint and
is not reproducible on SQLite, so it runs here via testcontainers.
"""

from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db.base import Base
from app.models.subscription import SubscriptionPlan, UserSubscription
from app.services.subscription_service import SubscriptionService

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def pg_container():
    try:
        from testcontainers.community.postgres import PostgresContainer
    except ImportError:
        pytest.skip("testcontainers not installed")
    try:
        container = PostgresContainer("pgvector/pgvector:pg16")
        container.start()
    except Exception as e:
        pytest.skip(f"pgvector container unavailable: {e}")
    yield container
    container.stop()


@pytest.fixture
async def pg_session(pg_container):
    url = pg_container.get_connection_url().replace("+psycopg2", "+asyncpg")
    if "+asyncpg" not in url:
        url = url.replace("postgresql://", "postgresql+asyncpg://")

    engine = create_async_engine(url)
    async with engine.begin() as conn:
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)

    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as session:
        for pid in ("free", "pro", "premium"):
            session.add(SubscriptionPlan(id=pid, name=pid.title(), price_usd=0.0))
        await session.commit()
        yield session
    await engine.dispose()


async def test_create_recovers_from_real_insert_race(pg_session):
    """Pre-check misses an existing row; the insert conflicts and recovers to an upgrade."""
    pg_session.add(
        UserSubscription(
            user_id="user-race",
            plan_id="pro",
            started_at=datetime.now(UTC).replace(tzinfo=None),
            expires_at=(datetime.now(UTC) + timedelta(days=30)).replace(tzinfo=None),
        )
    )
    await pg_session.commit()

    real_lookup = SubscriptionService.get_user_subscription
    calls = {"n": 0}

    async def race_lookup(user_id, session):
        calls["n"] += 1
        return None if calls["n"] == 1 else await real_lookup(user_id, session)

    with patch.object(SubscriptionService, "get_user_subscription", new=race_lookup):
        result = await SubscriptionService.create_subscription(
            user_id="user-race", plan_id="premium", session=pg_session
        )

    assert result.plan_id == "premium"
    count = await pg_session.scalar(
        select(func.count(UserSubscription.id)).where(UserSubscription.user_id == "user-race")
    )
    assert count == 1
