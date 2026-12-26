"""Abstract Base Class for LLM Providers."""

from abc import ABC, abstractmethod
from typing import TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)


class LLMProvider(ABC):
    """Interface for generative language model providers."""

    @abstractmethod
    async def check_health(self) -> bool:
        """Verify provider availability."""
        pass

    @abstractmethod
    async def generate_structured(self, prompt: str, schema: type[T]) -> T:
        """Generate structured output validated against a Pydantic schema."""
        pass
