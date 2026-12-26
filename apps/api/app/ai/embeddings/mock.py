"""Deterministic Mock Embedding Provider for Offline Testing and CI."""

import hashlib
import math
import re

from app.ai.embeddings.base import EmbeddingProvider
from app.core.config import settings


class MockEmbeddingProvider(EmbeddingProvider):
    """Generates deterministic 384-dimensional unit vectors using token feature hashing.

    Guarantees reproducible cosine similarities without requiring GPU/PyTorch or active Ollama.
    """

    def __init__(self, dimension: int = 384):
        self._dimension = dimension

    @property
    def dimension(self) -> int:
        return self._dimension

    def _hash_text_to_vector(self, text: str) -> list[float]:
        if settings.is_production:
            raise RuntimeError("Mock embeddings are disabled in production.")
        vec = [0.0] * self._dimension
        tokens = re.findall(r"\w+", text.lower())
        if not tokens:
            # Return baseline unit vector
            vec[0] = 1.0
            return vec

        for token in tokens:
            h = int(hashlib.sha256(token.encode("utf-8")).hexdigest(), 16)
            idx = h % self._dimension
            sign = 1.0 if ((h >> 16) % 2 == 0) else -1.0
            vec[idx] += sign

        # Compute L2 norm
        norm = math.sqrt(sum(v * v for v in vec))
        if norm > 1e-9:
            return [v / norm for v in vec]
        vec[0] = 1.0
        return vec

    async def embed_text(self, text: str) -> list[float]:
        return self._hash_text_to_vector(text)

    async def embed_batch(self, texts: list[str]) -> list[list[float]]:
        return [self._hash_text_to_vector(t) for t in texts]
