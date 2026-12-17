"""Deterministic mock LLM adapter for offline development and unit testing."""

import json
from typing import Callable, Type, TypeVar

from pydantic import BaseModel

from app.llm.base import LLMProvider
from app.models import PingStructuredOutput, TokenUsage

T = TypeVar("T", bound=BaseModel)


class MockLLMProvider(LLMProvider):
    """Returns deterministic schema-valid JSON without making network calls."""

    def __init__(
        self,
        *,
        max_retries: int = 2,
        custom_responder: Callable[[Type[BaseModel], str, str], str] | None = None,
    ) -> None:
        super().__init__(max_retries=max_retries)
        self.custom_responder = custom_responder
        self.call_count = 0

    async def _call_raw_json(
        self,
        *,
        system_instruction: str,
        user_prompt: str,
        schema: Type[T],
    ) -> tuple[str, TokenUsage]:
        self.call_count += 1

        if self.custom_responder is not None:
            raw_json = self.custom_responder(schema, system_instruction, user_prompt)
        elif schema is PingStructuredOutput:
            raw_json = json.dumps(
                {
                    "contact_name": "Alex Chen",
                    "role_or_company": "VP Eng at Acme",
                    "key_takeaway": "Needs SOC2 before Q3 and prefers async communication.",
                }
            )
        else:
            # Generic empty-safe fallback using schema defaults if available
            raw_json = schema().model_dump_json()

        usage = TokenUsage(
            input_tokens=max(10, len(user_prompt) // 4),
            output_tokens=max(10, len(raw_json) // 4),
            total_tokens=max(20, (len(user_prompt) + len(raw_json)) // 4),
            model="mock-llm",
        )
        return raw_json, usage
