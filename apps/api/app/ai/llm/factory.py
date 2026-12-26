"""LLM Provider Factory."""

from functools import lru_cache

from app.ai.llm.base import LLMProvider
from app.ai.llm.mock import MockLLMProvider
from app.ai.llm.ollama import OllamaLLMProvider
from app.core.config import settings


@lru_cache(maxsize=1)
def get_llm_provider() -> LLMProvider:
    """Instantiate active LLM provider based on application configuration."""
    provider_name = settings.LLM_PROVIDER.lower()

    if provider_name == "mock":
        return MockLLMProvider()

    if provider_name == "gemini":
        from app.ai.llm.gemini import GeminiLLMProvider

        return GeminiLLMProvider()

    # Default to Ollama with graceful fallback
    return OllamaLLMProvider(
        base_url=settings.OLLAMA_BASE_URL,
        model=settings.OLLAMA_MODEL,
        # The synchronous UI path needs a short deadline. Offline jobs can
        # construct a provider with a longer inference budget.
        timeout_seconds=min(25, settings.LLM_TIMEOUT_SECONDS),
        fallback_on_error=True,
    )
