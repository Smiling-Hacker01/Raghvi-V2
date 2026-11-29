"""Backfill pgvector embeddings for existing approved memories.

Run once after deploying the embedding column so memories created before this
feature become semantically retrievable:

    uv run python -m scripts.backfill_memory_embeddings
"""

import asyncio
import logging

from sqlalchemy import and_, select

from app.db.session import async_session_maker
from app.models.memory import Memory
from app.services.memory.embeddings import get_embedding_service

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("backfill_memory_embeddings")


async def backfill(batch_size: int = 100) -> int:
    """Embed every approved, non-encrypted memory that has no vector yet."""
    embedder = get_embedding_service()
    if not embedder.available:
        logger.error("No embedding provider configured; aborting.")
        return 0

    updated = 0
    async with async_session_maker() as session:
        if session.get_bind().dialect.name != "postgresql":
            logger.error("Backfill requires PostgreSQL with pgvector; aborting.")
            return 0

        memories = (
            await session.scalars(
                select(Memory).where(
                    and_(
                        Memory.approved_at.is_not(None),
                        Memory.deleted_at.is_(None),
                        Memory.is_encrypted.is_(False),
                        Memory.embedding.is_(None),
                    )
                )
            )
        ).all()
        logger.info(f"Found {len(memories)} memories to embed.")

        for index, memory in enumerate(memories, start=1):
            vector = await embedder.embed(memory.content)
            if vector is not None:
                memory.embedding = vector
                updated += 1
            if index % batch_size == 0:
                await session.commit()
                logger.info(f"Committed {index}/{len(memories)}")

        await session.commit()

    logger.info(f"Backfill complete: {updated} memories embedded.")
    return updated


if __name__ == "__main__":
    asyncio.run(backfill())
