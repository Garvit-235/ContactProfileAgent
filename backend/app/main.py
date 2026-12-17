"""FastAPI application entrypoint for the Contact Profile Agent."""

import asyncio
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from app.api import routes_contacts, routes_events, routes_notes, routes_gmail, routes_transcripts
from app.config import settings
from app.db import db_session, init_db
from app.ingestion.loader import seed_from_file
from app.ingestion.meet_sync import poll_meet_transcripts
from app.llm import LLMError, get_llm_provider
from app.models import (
    HealthStatus,
    LLMResult,
    PingPromptRequest,
    PingStructuredOutput,
)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize SQLite schema and seed synthetic dataset if empty."""
    init_db()
    with db_session() as conn:
        conn.execute(
            """UPDATE contact_profiles
            SET status = 'error', last_error = 'Previous update was interrupted. Please retry.'
            WHERE status = 'processing';"""
        )
        count = conn.execute("SELECT COUNT(*) AS c FROM contacts;").fetchone()["c"]
    if count == 0:
        seed_from_file(reset=False)
    poller = asyncio.create_task(poll_meet_transcripts())
    try:
        yield
    finally:
        poller.cancel()
        with suppress(asyncio.CancelledError):
            await poller


app = FastAPI(
    title="Contact Profile Agent API",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_origin],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(routes_contacts.router)
app.include_router(routes_notes.router)
app.include_router(routes_events.router)
app.include_router(routes_gmail.router)
app.include_router(routes_transcripts.router)


@app.get("/health", response_model=HealthStatus)
def health_check() -> HealthStatus:
    """Return service health and active configuration (without exposing secrets)."""
    api_key = settings.gemini_api_key.strip()
    gemini_configured = bool(api_key and api_key != "your_gemini_api_key_here")
    return HealthStatus(
        status="ok",
        llm_provider=settings.llm_provider,
        gemini_model=settings.gemini_model,
        gemini_configured=gemini_configured,
        database_path=str(settings.resolved_db_path),
    )


@app.post("/api/debug/llm-ping", response_model=LLMResult[PingStructuredOutput])
async def llm_ping(payload: PingPromptRequest) -> LLMResult[PingStructuredOutput]:
    """Smoke-test the configured LLM adapter with structured Pydantic output."""
    try:
        provider = get_llm_provider()
        return await provider.generate_structured(
            system_instruction=(
                "Extract the contact name, role/company, and a one-sentence takeaway "
                "strictly from the provided text."
            ),
            user_prompt=payload.text,
            schema=PingStructuredOutput,
        )
    except LLMError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
