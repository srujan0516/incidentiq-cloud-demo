"""Ollama LLM Provider for Structured RCA Generation."""

import json
import logging
from typing import TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from app.ai.llm.base import LLMProvider
from app.ai.llm.mock import MockLLMProvider
from app.core.config import settings

logger = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)


class LLMUnavailableError(Exception):
    """Raised when configured LLM provider cannot be contacted."""

    pass


class OllamaLLMProvider(LLMProvider):
    """Generates structured JSON responses using local Ollama model."""

    def __init__(
        self,
        base_url: str | None = None,
        model: str | None = None,
        timeout_seconds: int = 25,
        fallback_on_error: bool = True,
    ):
        self.base_url = (base_url or settings.OLLAMA_BASE_URL).rstrip("/")
        self.model = model or settings.OLLAMA_MODEL
        self.timeout_seconds = timeout_seconds
        self.fallback_on_error = fallback_on_error
        self._fallback_provider = MockLLMProvider()

    async def check_health(self) -> bool:
        """Verify Ollama service is reachable and responsive."""
        try:
            async with httpx.AsyncClient(timeout=4.0) as client:
                res = await client.get(f"{self.base_url}/api/tags")
                return res.status_code == 200
        except Exception:
            return False

    async def generate_structured(self, prompt: str, schema: type[T]) -> T:
        """Constrain decoding to the requested schema and validate the response locally."""
        failure = "the model returned an invalid structured response"
        try:
            timeout = httpx.Timeout(self.timeout_seconds, connect=min(5, self.timeout_seconds))
            async with httpx.AsyncClient(timeout=timeout) as client:
                res = await client.post(
                    f"{self.base_url}/api/generate",
                    json={
                        "model": self.model,
                        "prompt": prompt,
                        "format": schema.model_json_schema(),
                        "stream": False,
                        "options": {
                            "temperature": 0.1,
                            "num_predict": 768,
                            "num_ctx": 4096,
                        },
                    },
                )
                if res.status_code == 200:
                    payload = res.json()
                    response_text = payload.get("response", "").strip()
                    # Strip markdown json wrappers if returned by LLM
                    if response_text.startswith("```json"):
                        response_text = response_text[7:]
                    elif response_text.startswith("```"):
                        response_text = response_text[3:]
                    if response_text.endswith("```"):
                        response_text = response_text[:-3]
                    response_text = response_text.strip()

                    try:
                        parsed_json = json.loads(response_text)
                        return schema.model_validate(parsed_json)
                    except (json.JSONDecodeError, ValidationError):
                        logger.warning("Ollama output did not conform to the required schema.")
                else:
                    failure = f"the model server returned HTTP {res.status_code}"
                    logger.warning("Ollama returned HTTP %s", res.status_code)
        except httpx.TimeoutException:
            failure = "model inference timed out"
            logger.warning("Ollama inference timed out")
        except (httpx.HTTPError, ValueError, AttributeError) as exc:
            if isinstance(exc, httpx.HTTPError):
                failure = "the model server could not be reached"
            logger.warning("Ollama inference failed (%s)", type(exc).__name__)

        if self.fallback_on_error and not settings.is_production:
            logger.warning("Using a simulated response for local development.")
            return await self._fallback_provider.generate_structured(prompt, schema)

        raise LLMUnavailableError(f"RCA unavailable because {failure}.")
