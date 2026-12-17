"""Google Gemini API adapter using the current google-genai Interactions API."""

from typing import Type, TypeVar

from google import genai
from pydantic import BaseModel

from app.llm.base import LLMError, LLMProvider
from app.models import TokenUsage

T = TypeVar("T", bound=BaseModel)


class GeminiProvider(LLMProvider):
    """Calls Gemini via google.genai client.aio.interactions.create with JSON schema enforcement."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str = "gemini-3.5-flash-lite",
        timeout_seconds: float = 60.0,
        max_retries: int = 1,
    ) -> None:
        super().__init__(max_retries=max_retries)
        if not api_key or api_key == "your_gemini_api_key_here":
            raise LLMError(
                "GEMINI_API_KEY is missing. Set it in .env or switch LLM_PROVIDER=mock."
            )
        self.model = model
        self.timeout_seconds = timeout_seconds
        self.client = genai.Client(api_key=api_key)

    async def _call_raw_json(
        self,
        *,
        system_instruction: str,
        user_prompt: str,
        schema: Type[T],
    ) -> tuple[str, TokenUsage]:
        interaction = await self.client.aio.interactions.create(
            model=self.model,
            system_instruction=system_instruction,
            input=user_prompt,
            store=False,
            response_format={
                "type": "text",
                "mime_type": "application/json",
                "schema": schema.model_json_schema(),
            },
            timeout=self.timeout_seconds,
        )

        usage_obj = getattr(interaction, "usage", None)
        usage = TokenUsage(
            input_tokens=(getattr(usage_obj, "total_input_tokens", None) or 0),
            output_tokens=(getattr(usage_obj, "total_output_tokens", None) or 0),
            total_tokens=(getattr(usage_obj, "total_tokens", None) or 0),
            model=self.model,
        )

        return interaction.output_text or "", usage
