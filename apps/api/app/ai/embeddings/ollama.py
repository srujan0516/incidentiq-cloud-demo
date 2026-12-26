"""Ollama Embedding Provider."""

import logging
import math

import httpx

from app.ai.embeddings.base import EmbeddingProvider
from app.ai.embeddings.mock import MockEmbeddingProvider
from app.core.config import settings

logger = logging.getLogger(__name__)


class OllamaEmbeddingProvider(EmbeddingProvider):
    """Generates embeddings using Ollama's local embeddings API."""

    def __init__(
        self,
        base_url: str | None = None,
        model: str | None = None,
        dimension: int = 384,
        fallback_on_error: bool = True,
    ):
        self.base_url = (base_url or settings.OLLAMA_BASE_URL).rstrip("/")
        self.model = model or "all-minilm"
        self._dimension = dimension
        self.fallback_on_error = fallback_on_error
        self._fallback_provider = MockEmbeddingProvider(dimension=dimension)

    @property
    def dimension(self) -> int:
        return self._dimension

    async def embed_text(self, text: str) -> list[float]:
        """Embed text using Ollama /api/embeddings with graceful fallback."""
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                res = await client.post(
                    f"{self.base_url}/api/embeddings",
                    json={"model": self.model, "prompt": text},
                )
                if res.status_code == 200:
                    data = res.json()
                    embedding = data.get("embedding")
                    if (
                        isinstance(embedding, list)
                        and len(embedding) == self._dimension
                        and all(type(x) in (int, float) and math.isfinite(x) for x in embedding)
                    ):
                        return [float(x) for x in embedding]
                logger.warning("Invalid embedding response (HTTP %s)", res.status_code)
        except (httpx.HTTPError, ValueError, AttributeError, TypeError, OverflowError) as exc:
            logger.warning("Ollama embedding failed (%s)", type(exc).__name__)

        if self.fallback_on_error and not settings.is_production:
            return await self._fallback_provider.embed_text(text)
        raise RuntimeError("Ollama embedding service is currently unavailable.")

    async def embed_batch(self, texts: list[str]) -> list[list[float]]:
        """Embed a batch of texts sequentially or via fallback."""
        embeddings = []
        for text in texts:
            emb = await self.embed_text(text)
            embeddings.append(emb)
        return embeddings
