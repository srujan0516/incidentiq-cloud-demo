"""Embedding Provider Factory."""

from functools import lru_cache

from app.ai.embeddings.base import EmbeddingProvider
from app.ai.embeddings.mock import MockEmbeddingProvider
from app.ai.embeddings.ollama import OllamaEmbeddingProvider
from app.core.config import settings


@lru_cache(maxsize=1)
def get_embedding_provider() -> EmbeddingProvider:
    """Instantiate active embedding provider based on environment configuration."""
    provider_name = settings.EMBEDDING_PROVIDER.lower()

    if provider_name == "mock":
        return MockEmbeddingProvider(dimension=settings.EMBEDDING_DIMENSION)

    # Default to Ollama with graceful fallback
    return OllamaEmbeddingProvider(
        base_url=settings.OLLAMA_BASE_URL,
        model=settings.EMBEDDING_MODEL,
        dimension=settings.EMBEDDING_DIMENSION,
        fallback_on_error=True,
    )
