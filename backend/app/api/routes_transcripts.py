"""Add meeting transcripts as evidence for an existing contact."""

import re

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, field_validator

from app.agent.queue import refresh_queue
from app.db import db_session
from app.ingestion.events import ingest_transcript_event, utc_now_iso

router = APIRouter(prefix="/api", tags=["transcripts"])


class CreateTranscriptRequest(BaseModel):
    title: str = Field(max_length=200)
    text: str = Field(max_length=500_000)
    user_id: str

    @field_validator("title", "text")
    @classmethod
    def nonempty(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Must not be empty")
        return value


def parse_transcript(text: str) -> list[dict]:
    """Preserve unlabelled text and treat supplied speaker labels as unverified."""
    turns: list[dict] = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        match = re.match(r"^([^:\n]{1,80}):\s+(.+)$", line)
        if match:
            turns.append({"speakerName": match.group(1).strip(), "text": match.group(2)})
        elif turns:
            turns[-1]["text"] += "\n" + line
        else:
            turns.append({"speakerName": "Unknown", "text": line})
    # The existing chunker groups utterances, so split oversized turns first.
    result = []
    for turn in turns:
        text = turn["text"]
        while text:
            part = text[:2000]
            text = text[2000:]
            result.append({**turn, "text": part, "startTime": "", "endTime": ""})
    return result


@router.post("/contacts/{contact_id}/transcript-imports", status_code=201)
async def create_transcript(contact_id: str, payload: CreateTranscriptRequest) -> dict:
    with db_session() as conn:
        if not conn.execute("SELECT 1 FROM contacts WHERE id = ?", (contact_id,)).fetchone():
            raise HTTPException(status_code=404, detail="Contact not found.")
        if not conn.execute("SELECT 1 FROM users WHERE id = ?", (payload.user_id,)).fetchone():
            raise HTTPException(status_code=404, detail="User not found.")
    meeting_id = ingest_transcript_event(contact_id, {
        "title": payload.title, "startedAt": utc_now_iso(), "ownerUserIds": ["*"],
    }, parse_transcript(payload.text))
    refresh_queue.enqueue_debounced(contact_id)
    return {"id": meeting_id, "contact_id": contact_id, "refresh_queued": True}
