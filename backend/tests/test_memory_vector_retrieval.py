"""Vector memory retrieval tests against a real pgvector PostgreSQL.

Uses testcontainers so the pgvector query path is exercised for real, with a
deterministic fake embedder. The headline test proves the former 70-newest
recency cap no longer hides relevant older memories.
"""

from datetime import datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db.base import Base
from app.models.memory import Memory
from app.services.memory.embeddings import EmbeddingService
from app.services.memory.retrieval import TFIDFRetriever, VectorRetriever

pytestmark = pytest.mark.integration

RELEVANT = "my sister Priya birthday is on November 15"
QUERY = "when is my sister's birthday"


@pytest.fixture(scope="module")
def pg_container():
    try:
        from testcontainers.community.postgres import PostgresContainer
    except ImportError:
        pytest.skip("testcontainers not installed")

    try:
        container = PostgresContainer("pgvector/pgvector:pg16")
        container.start()
    except Exception as e:  # Docker not running / image unavailable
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
        # Reset schema per test — the container is shared across the module.
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)

    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as session:
        yield session
    await engine.dispose()


async def _seed(session, embedder, newer_count: int = 80) -> None:
    base = datetime(2026, 1, 1)

    oldest = Memory(user_id="u1", content=RELEVANT, approved_at=base, created_at=base)
    oldest.embedding = await embedder.embed(RELEVANT)
    session.add(oldest)

    for i in range(newer_count):
        note = f"random note about project alpha task number {i}"
        memory = Memory(
            user_id="u1",
            content=note,
            approved_at=base,
            created_at=base + timedelta(days=i + 1),
        )
        memory.embedding = await embedder.embed(note)
        session.add(memory)

    await session.commit()


async def test_vector_retrieval_finds_relevant_memory_past_recency_cap(pg_session):
    """The relevant memory is the OLDEST of 81 — the old TF-IDF path (70 newest) misses it."""
    embedder = EmbeddingService(provider="fake")
    await _seed(pg_session, embedder)

    vector_results = await VectorRetriever(top_k=5, embedder=embedder).retrieve(
        user_id="u1", query=QUERY, session=pg_session
    )
    assert any("Priya birthday" in m.content for m in vector_results)

    # The former keyword path only looks at the 70 newest, so it cannot see it.
    keyword_results = await TFIDFRetriever(top_k=5).retrieve(
        user_id="u1", query=QUERY, session=pg_session
    )
    assert not any("Priya birthday" in m.content for m in keyword_results)


async def test_vector_retrieval_scopes_by_user(pg_session):
    embedder = EmbeddingService(provider="fake")
    base = datetime(2026, 1, 1)
    other = Memory(user_id="u2", content=RELEVANT, approved_at=base, created_at=base)
    other.embedding = await embedder.embed(RELEVANT)
    pg_session.add(other)
    await pg_session.commit()

    results = await VectorRetriever(top_k=5, embedder=embedder).retrieve(
        user_id="u1", query=QUERY, session=pg_session
    )
    assert results == []


async def test_vector_retrieval_excludes_deleted_and_pending(pg_session):
    embedder = EmbeddingService(provider="fake")
    base = datetime(2026, 1, 1)

    deleted = Memory(
        user_id="u1", content=RELEVANT, approved_at=base, created_at=base, deleted_at=base
    )
    deleted.embedding = await embedder.embed(RELEVANT)
    pending = Memory(user_id="u1", content=RELEVANT, approved_at=None, created_at=base)
    pending.embedding = await embedder.embed(RELEVANT)
    pg_session.add_all([deleted, pending])
    await pg_session.commit()

    results = await VectorRetriever(top_k=5, embedder=embedder).retrieve(
        user_id="u1", query=QUERY, session=pg_session
    )
    assert results == []
