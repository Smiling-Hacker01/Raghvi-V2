"""PostgreSQL-backed tests for constraints SQLite cannot enforce.

The main suite runs on SQLite, which does not enforce these unique constraints.
These run against a real PostgreSQL via testcontainers.
"""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db.base import Base
from app.models.conversation import Conversation
from app.models.subscription import SubscriptionPlan, UserSubscription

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
        yield session
    await engine.dispose()


async def test_one_conversation_per_user_is_enforced(pg_session):
    pg_session.add(Conversation(user_id="user-1", title="A"))
    await pg_session.commit()
    pg_session.add(Conversation(user_id="user-1", title="B"))
    with pytest.raises(IntegrityError):
        await pg_session.commit()
    await pg_session.rollback()


async def test_subscription_user_id_is_unique(pg_session):
    def _sub():
        return UserSubscription(
            user_id="user-2",
            plan_id="pro",
            started_at=datetime.now(UTC).replace(tzinfo=None),
            expires_at=(datetime.now(UTC) + timedelta(days=30)).replace(tzinfo=None),
        )

    pg_session.add(_sub())
    await pg_session.commit()
    pg_session.add(_sub())
    with pytest.raises(IntegrityError):
        await pg_session.commit()
    await pg_session.rollback()
