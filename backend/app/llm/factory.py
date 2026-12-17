"""Factory for instantiating the configured LLM provider."""

from app.config import settings
from app.llm.base import LLMError, LLMProvider
from app.llm.gemini import GeminiProvider
from app.llm.mock import MockLLMProvider


def get_llm_provider() -> LLMProvider:
    """Return the configured LLMProvider instance based on settings.llm_provider."""
    provider_name = settings.llm_provider.strip().lower()

    if provider_name == "gemini":
        return GeminiProvider(
            api_key=settings.gemini_api_key,
            model=settings.gemini_model,
            timeout_seconds=settings.llm_timeout_seconds,
            max_retries=settings.llm_max_retries,
        )
    if provider_name == "mock":
        return MockLLMProvider(max_retries=settings.llm_max_retries)

    raise LLMError(
        f"Unsupported LLM_PROVIDER='{settings.llm_provider}'. Expected 'gemini' or 'mock'."
    )
