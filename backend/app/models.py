"""Shared Pydantic models used across the LLM layer, agent, and API."""

from typing import Generic, TypeVar
from pydantic import BaseModel, Field

T = TypeVar("T", bound=BaseModel)


class TokenUsage(BaseModel):
    """Token accounting returned by an LLM call."""

    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    model: str = ""


class LLMResult(BaseModel, Generic[T]):
    """Structured LLM response paired with token usage metadata."""

    data: T
    usage: TokenUsage


class HealthStatus(BaseModel):
    """API health check response."""

    status: str = "ok"
    llm_provider: str
    gemini_model: str
    gemini_configured: bool
    database_path: str


class PingPromptRequest(BaseModel):
    """Request payload for verifying the LLM adapter end-to-end."""

    text: str = Field(
        default="Alex Chen (VP Eng at Acme) emailed: 'We must pass SOC2 before Q3, and I prefer async Slack/email over long calls.'",
        description="Sample text to extract a quick structured summary from.",
    )


class PingStructuredOutput(BaseModel):
    """Minimal structured schema used by the /api/debug/llm-ping endpoint."""

    contact_name: str = Field(description="Name of the person mentioned.")
    role_or_company: str = Field(description="Role and/or company mentioned.")
    key_takeaway: str = Field(description="One-sentence summary of the note.")
