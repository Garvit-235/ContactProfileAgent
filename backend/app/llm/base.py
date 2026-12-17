"""Abstract LLM adapter interface with retry and schema validation."""

import asyncio
import logging
from abc import ABC, abstractmethod
from typing import Type, TypeVar

from pydantic import BaseModel, ValidationError

from app.models import LLMResult, TokenUsage

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)


class LLMError(Exception):
    """Raised when an LLM call fails, times out, or returns invalid structured output."""


class LLMProvider(ABC):
    """Provider-agnostic interface so Gemini can be swapped for Ollama/Groq/etc."""

    def __init__(self, max_retries: int = 2) -> None:
        self.max_retries = max_retries

    @abstractmethod
    async def _call_raw_json(
        self,
        *,
        system_instruction: str,
        user_prompt: str,
        schema: Type[T],
    ) -> tuple[str, TokenUsage]:
        """Execute a single provider call and return (raw_json_text, TokenUsage)."""

    async def generate_structured(
        self,
        *,
        system_instruction: str,
        user_prompt: str,
        schema: Type[T],
    ) -> LLMResult[T]:
        """Call the provider with retries and validate output against a Pydantic model."""
        last_error: Exception | None = None

        for attempt in range(1, self.max_retries + 2):
            try:
                raw_text, usage = await self._call_raw_json(
                    system_instruction=system_instruction,
                    user_prompt=user_prompt,
                    schema=schema,
                )
                if not raw_text or not raw_text.strip():
                    raise ValueError("LLM returned an empty response body.")

                parsed = schema.model_validate_json(raw_text)
                return LLMResult(data=parsed, usage=usage)

            except (ValidationError, ValueError) as exc:
                last_error = exc
                logger.warning(
                    "LLM structured output validation failed (attempt %d/%d): %s",
                    attempt,
                    self.max_retries + 1,
                    exc,
                )
            except Exception as exc:
                last_error = exc
                logger.warning(
                    "LLM provider error (attempt %d/%d): %s",
                    attempt,
                    self.max_retries + 1,
                    exc,
                )

            if attempt <= self.max_retries:
                await asyncio.sleep(0.5 * attempt)

        raise LLMError(
            f"LLM failed after {self.max_retries + 1} attempt(s): {last_error}"
        ) from last_error
