"""Unit tests for the embedding service (no database or Docker required)."""

import pytest

from app.models.memory import EMBEDDING_DIM
from app.services.memory.embeddings import EmbeddingService


async def test_fake_embedding_has_expected_dimension():
    vector = await EmbeddingService(provider="fake").embed("hello world")
    assert vector is not None
    assert len(vector) == EMBEDDING_DIM


async def test_fake_embedding_is_deterministic():
    embedder = EmbeddingService(provider="fake")
    assert await embedder.embed("same text") == await embedder.embed("same text")


async def test_related_text_is_closer_than_unrelated():
    embedder = EmbeddingService(provider="fake")
    a = await embedder.embed("my sister birthday is in november")
    b = await embedder.embed("when is my sister birthday")
    c = await embedder.embed("the stock market crashed today")

    def cosine(x, y):
        return sum(i * j for i, j in zip(x, y, strict=True))

    assert cosine(a, b) > cosine(a, c)


async def test_empty_text_returns_none():
    assert await EmbeddingService(provider="fake").embed("   ") is None


async def test_unconfigured_provider_returns_none_and_is_unavailable():
    embedder = EmbeddingService(provider="nonexistent")
    assert embedder.available is False
    assert await embedder.embed("anything") is None


@pytest.mark.parametrize("provider,expected", [("fake", True), ("nonexistent", False)])
async def test_available_flag(provider, expected):
    assert EmbeddingService(provider=provider).available is expected
