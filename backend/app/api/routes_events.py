"""Routes for simulating live CRM events, custom email/transcript injection, and demo controls."""

from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app.agent.queue import refresh_queue
from app.db import db_session
from app.ingestion.events import (
    apply_staged_event,
    ingest_email_event,
    ingest_transcript_event,
    utc_now_iso,
)
from app.ingestion.loader import seed_from_file
from app.llm.base import LLMError

router = APIRouter(prefix="/api", tags=["events"])


class InjectEmailRequest(BaseModel):
    from_email: str
    from_name: str
    subject: str
    body_text: str = Field(min_length=1)
    mailbox_user_id: str = "usr_sarah"
    is_inbound: bool = True


class InjectUtterance(BaseModel):
    speaker_name: str
    speaker_user_id: str | None = None
    text: str = Field(min_length=1)
    start_time: str = "00:00:00"
    end_time: str = "00:00:25"


class InjectTranscriptRequest(BaseModel):
    title: str
    attendees: list[str] = Field(default_factory=list)
    owner_user_ids: list[str] = Field(default_factory=lambda: ["usr_sarah"])
    utterances: list[InjectUtterance] = Field(min_length=1)


class FailureModeRequest(BaseModel):
    simulate_next_failure: bool


@router.get("/events")
def list_staged_events() -> list[dict[str, Any]]:
    """Return all staged simulated_live_events ordered by seq."""
    with db_session() as conn:
        rows = conn.execute(
            """
            SELECT id, seq, event_type, contact_id, description, applied
            FROM simulated_live_events
            ORDER BY seq ASC;
            """
        ).fetchall()
    return [dict(r) for r in rows]


@router.post("/events/{event_id}/apply")
async def apply_selected_staged_event(event_id: str) -> dict[str, Any]:
    """Apply one selected staged event and refresh only its contact."""
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM simulated_live_events WHERE id = ?;", (event_id,)
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Staged event not found.")
    if row["applied"]:
        raise HTTPException(status_code=409, detail="This event was already applied.")

    applied = apply_staged_event(dict(row))
    try:
        result = await refresh_queue.run_refresh_now(applied["contact_id"])
    except LLMError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {
        "event": applied,
        "refreshed_contact_id": applied["contact_id"],
        "version": result.synthesis.version,
    }


@router.post("/events/next")
async def apply_next_staged_event() -> dict[str, Any]:
    """Apply the next unapplied staged event and refresh the affected contact."""
    with db_session() as conn:
        row = conn.execute(
            """
            SELECT * FROM simulated_live_events
            WHERE applied = 0
            ORDER BY seq ASC
            LIMIT 1;
            """
        ).fetchone()

    if row is None:
        return {"done": True, "message": "All staged live events have already been applied."}

    applied = apply_staged_event(dict(row))
    refresh_error: str | None = None
    refresh_stats: dict[str, Any] | None = None
    try:
        res = await refresh_queue.run_refresh_now(applied["contact_id"])
        refresh_stats = {
            "version": res.synthesis.version,
            "cache_hits": res.extraction.cache_hits,
            "sources_extracted": res.extraction.sources_extracted,
            "sources_deleted": res.extraction.sources_deleted,
            "total_tokens": (
                res.extraction.token_usage.total_tokens
                + res.synthesis.token_usage.total_tokens
            ),
        }
    except LLMError as exc:
        refresh_error = str(exc)

    return {
        "done": False,
        "event": applied,
        "refresh": refresh_stats,
        "refresh_error": refresh_error,
    }


@router.post("/events/burst")
async def replay_burst(count: int = Query(default=2, ge=1, le=8)) -> dict[str, Any]:
    """Apply up to `count` staged events back-to-back and coalesce refreshes per contact."""
    with db_session() as conn:
        rows = conn.execute(
            """
            SELECT * FROM simulated_live_events
            WHERE applied = 0
            ORDER BY seq ASC
            LIMIT ?;
            """,
            (count,),
        ).fetchall()

    if not rows:
        return {"applied_events": [], "message": "No pending staged events."}

    applied_events: list[dict[str, Any]] = []
    touched_contacts: list[str] = []
    for r in rows:
        info = apply_staged_event(dict(r))
        applied_events.append(info)
        if info["contact_id"] not in touched_contacts:
            touched_contacts.append(info["contact_id"])
        refresh_queue.enqueue_debounced(info["contact_id"])

    await refresh_queue.drain()
    return {
        "applied_events": applied_events,
        "refreshed_contacts": touched_contacts,
    }


@router.post("/contacts/{contact_id}/emails")
async def inject_email(contact_id: str, payload: InjectEmailRequest) -> dict[str, Any]:
    """Add a custom email for a contact from the UI/API and refresh its profile."""
    with db_session() as conn:
        if conn.execute("SELECT id FROM contacts WHERE id = ?;", (contact_id,)).fetchone() is None:
            raise HTTPException(status_code=404, detail="Contact not found.")

    email_id = ingest_email_event(
        contact_id,
        {
            "fromEmail": payload.from_email,
            "fromName": payload.from_name,
            "subject": payload.subject,
            "bodyText": payload.body_text,
            "mailboxUserId": payload.mailbox_user_id,
            "isInbound": payload.is_inbound,
            "sentAt": utc_now_iso(),
        },
        [payload.mailbox_user_id],
    )

    refresh_error: str | None = None
    try:
        await refresh_queue.run_refresh_now(contact_id)
    except LLMError as exc:
        refresh_error = str(exc)

    return {"email_id": email_id, "contact_id": contact_id, "refresh_error": refresh_error}


@router.post("/contacts/{contact_id}/transcripts")
async def inject_transcript(
    contact_id: str, payload: InjectTranscriptRequest
) -> dict[str, Any]:
    """Add a custom meeting transcript for a contact from the UI/API and refresh."""
    with db_session() as conn:
        if conn.execute("SELECT id FROM contacts WHERE id = ?;", (contact_id,)).fetchone() is None:
            raise HTTPException(status_code=404, detail="Contact not found.")

    meeting_id = ingest_transcript_event(
        contact_id,
        {
            "title": payload.title,
            "attendees": payload.attendees,
            "ownerUserIds": payload.owner_user_ids,
            "startedAt": utc_now_iso(),
        },
        [
            {
                "ordinal": idx,
                "speakerName": u.speaker_name,
                "speakerUserId": u.speaker_user_id,
                "text": u.text,
                "startTime": u.start_time,
                "endTime": u.end_time,
            }
            for idx, u in enumerate(payload.utterances, start=1)
        ],
    )

    refresh_error: str | None = None
    try:
        await refresh_queue.run_refresh_now(contact_id)
    except LLMError as exc:
        refresh_error = str(exc)

    return {"meeting_id": meeting_id, "contact_id": contact_id, "refresh_error": refresh_error}


@router.post("/demo/reset")
def reset_demo_database() -> dict[str, Any]:
    """Reset SQLite back to the clean initial synthetic CRM dataset."""
    summary = seed_from_file(reset=True)
    return {"reset": True, "summary": summary}


@router.get("/demo/failure-mode")
def get_failure_mode() -> dict[str, bool]:
    """Check whether simulated LLM failure mode is armed."""
    return {"simulate_next_failure": refresh_queue.simulate_next_failure}


@router.post("/demo/failure-mode")
def set_failure_mode(payload: FailureModeRequest) -> dict[str, bool]:
    """Arm or disarm simulated LLM failure for reliability demos."""
    refresh_queue.simulate_next_failure = payload.simulate_next_failure
    return {"simulate_next_failure": refresh_queue.simulate_next_failure}
