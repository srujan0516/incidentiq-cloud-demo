"""Gemini LLM Provider for Structured RCA Generation."""

import json
import logging
import os
import re
from typing import TypeVar

from pydantic import BaseModel

from app.ai.llm.base import LLMProvider
from app.ai.llm.mock import MockLLMProvider

logger = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)


class GeminiLLMProvider(LLMProvider):
    """Generates structured RCA reports using Google Gemini LLM."""

    def __init__(
        self,
        api_key: str | None = None,
        model: str = "gemini-2.5-flash",
        timeout_seconds: float = 60.0,
        fallback_on_error: bool = True,
    ):
        self.api_key = api_key or os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
        self.model = model
        self.timeout_seconds = timeout_seconds
        self.fallback_on_error = fallback_on_error
        self._fallback_provider = MockLLMProvider()
        self._client = None

    def _get_client(self):
        if self._client is None:
            if not self.api_key:
                raise ValueError("GEMINI_API_KEY environment variable is not set.")
            try:
                from google import genai
                self._client = genai.Client(api_key=self.api_key)
            except ImportError:
                import google.generativeai as gai
                gai.configure(api_key=self.api_key)
                self._client = gai
        return self._client

    async def check_health(self) -> bool:
        """Verify Gemini API connectivity."""
        if not self.api_key:
            return False
        try:
            client = self._get_client()
            if hasattr(client, "models"):
                resp = client.models.generate_content(
                    model=self.model,
                    contents="Ping",
                )
                return bool(resp and resp.text)
            else:
                model = client.GenerativeModel(self.model)
                resp = model.generate_content("Ping")
                return bool(resp and resp.text)
        except Exception as exc:
            logger.warning(f"Gemini health check failed: {exc}")
            return False

    async def generate_structured(self, prompt: str, schema: type[T]) -> T:
        """Query Gemini model and parse structured JSON into target Pydantic schema."""
        try:
            client = self._get_client()
            system_and_prompt = (
                f"{prompt}\n\n"
                f"IMPORTANT: You MUST respond ONLY with valid, raw JSON matching this schema:\n"
                f"{json.dumps(schema.model_json_schema(), indent=2)}\n"
                f"Do not include Markdown triple backticks unless necessary, output clean JSON."
            )

            raw_text = ""
            if hasattr(client, "models"):
                # modern google-genai SDK
                resp = client.models.generate_content(
                    model=self.model,
                    contents=system_and_prompt,
                )
                raw_text = resp.text or ""
            else:
                # legacy google-generativeai SDK
                model = client.GenerativeModel(self.model)
                resp = model.generate_content(system_and_prompt)
                raw_text = resp.text or ""

            # Extract JSON from response text (handling possible ```json blocks)
            cleaned = raw_text.strip()
            match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", cleaned)
            if match:
                cleaned = match.group(1).strip()

            parsed = json.loads(cleaned)
            return schema.model_validate(parsed)

        except Exception as exc:
            logger.error(f"Gemini RCA generation failed: {exc}")
            if self.fallback_on_error:
                logger.warning("Falling back to deterministic MockLLMProvider.")
                return await self._fallback_provider.generate_structured(prompt, schema)
            raise exc
