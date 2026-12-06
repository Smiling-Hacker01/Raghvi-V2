"""Embedding generation for semantic memory retrieval.

Provider-agnostic. Defaults to Gemini `text-embedding-004` (768-dim). When no
provider is configured it returns ``None`` so callers degrade gracefully to
keyword retrieval, and a deterministic ``fake`` provider backs the test suite.
"""

import asyncio
import hashlib
import logging
import math

from app.core.config import get_settings
from app.models.memory import EMBEDDING_DIM

logger = logging.getLogger(__name__)


class EmbeddingService:
    """Turns text into a fixed-length vector for cosine similarity search."""

    def __init__(self, provider: str | None = None):
        settings = get_settings()
        self.provider = (provider or settings.embedding_provider).lower()
        self.model = settings.embedding_model
        self._gemini_key = settings.gemini_api_key

    async def embed(self, text: str) -> list[float] | None:
        """Embed a single string, or return None when embedding is unavailable."""
        text = (text or "").strip()
        if not text:
            return None

        if self.provider == "fake":
            return self._embed_fake(text)

        if self.provider == "gemini" and self._gemini_key:
            try:
                # Bound the call so a slow/hung embedding request degrades to
                # keyword retrieval instead of stalling the chat response.
                timeout = get_settings().embedding_timeout_seconds
                return await asyncio.wait_for(self._embed_gemini(text), timeout=timeout)
            except TimeoutError:
                logger.warning(f"Gemini embedding timed out after {timeout}s; using keyword search")
                return None
            except Exception as e:
                logger.warning(f"Gemini embedding failed ({type(e).__name__}): {str(e)[:120]}")
                return None

        logger.debug(f"No embedding provider available for '{self.provider}'")
        return None

    @property
    def available(self) -> bool:
        """True when embed() can actually produce vectors in this environment."""
        return self.provider == "fake" or (self.provider == "gemini" and bool(self._gemini_key))

    async def _embed_gemini(self, text: str) -> list[float]:
        from google.genai import Client
        from google.genai.types import EmbedContentConfig

        client = Client(api_key=self._gemini_key)
        response = await asyncio.to_thread(
            client.models.embed_content,
            model=self.model,
            contents=text,
            config=EmbedContentConfig(output_dimensionality=EMBEDDING_DIM),
        )
        values = list(response.embeddings[0].values)
        if len(values) != EMBEDDING_DIM:
            raise ValueError(f"Embedding dimension {len(values)} != expected {EMBEDDING_DIM}")

        # gemini-embedding-001 does not normalise sub-3072 outputs; cosine search
        # expects unit vectors, so normalise here.
        norm = math.sqrt(sum(v * v for v in values))
        return [v / norm for v in values] if norm > 0 else values

    @staticmethod
    def _embed_fake(text: str) -> list[float]:
        """Deterministic hashed bag-of-words vector for tests and offline use.

        Shared tokens produce overlapping components, so semantically similar
        text lands closer in cosine space — enough to exercise the real query path.
        """
        vector = [0.0] * EMBEDDING_DIM
        for token in text.lower().split():
            # Not security-sensitive: a stable token->bucket hash for the fake embedder.
            digest = hashlib.md5(token.encode("utf-8"), usedforsecurity=False).hexdigest()
            vector[int(digest, 16) % EMBEDDING_DIM] += 1.0

        norm = math.sqrt(sum(v * v for v in vector))
        if norm == 0.0:
            return vector
        return [v / norm for v in vector]


def get_embedding_service(provider: str | None = None) -> EmbeddingService:
    return EmbeddingService(provider=provider)
