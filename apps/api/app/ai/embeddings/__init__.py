"""Embeddings and Vectorization Package."""

from app.ai.embeddings.base import EmbeddingProvider
from app.ai.embeddings.factory import get_embedding_provider
from app.ai.embeddings.mock import MockEmbeddingProvider
from app.ai.embeddings.ollama import OllamaEmbeddingProvider

__all__ = [
    "EmbeddingProvider",
    "get_embedding_provider",
    "MockEmbeddingProvider",
    "OllamaEmbeddingProvider",
]
