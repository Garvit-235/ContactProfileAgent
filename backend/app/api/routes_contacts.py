"""Routes for users, contacts, generated profiles, and citation source inspection."""

import json
import uuid
import re

from pydantic import BaseModel, Field, field_validator
from typing import Any

from fastapi import APIRouter, HTTPException, Query

from app.agent.pipeline import _has_source_access, get_contact_profile_view
from app.agent.queue import refresh_queue
from app.db import db_session
from app.llm.base import LLMError

router = APIRouter(prefix="/api", tags=["contacts"])


class PersonInput(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    email: str = Field(min_length=3, max_length=254)

    @field_validator("name", "email")
    @classmethod
    def clean(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("This field is required.")
        return value

    @field_validator("email")
    @classmethod
    def email_format(cls, value: str) -> str:
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value):
            raise ValueError("Enter a valid email address.")
        return value.lower()


class ContactInput(PersonInput):
    company: str = Field(default="", max_length=200)
    title: str = Field(default="", max_length=200)


@router.post("/users", status_code=201)
def create_user(payload: PersonInput) -> dict[str, str]:
    with db_session() as conn:
        if conn.execute("SELECT 1 FROM users WHERE lower(email) = ?", (payload.email,)).fetchone():
            raise HTTPException(status_code=409, detail="A user with this email already exists.")
        user_id = "usr_" + uuid.uuid4().hex
        conn.execute("INSERT INTO users (id, name, email, role) VALUES (?, ?, ?, ?)",
                     (user_id, payload.name, payload.email, "user"))
    return {"id": user_id, "name": payload.name, "email": payload.email}


@router.post("/contacts", status_code=201)
def create_contact(payload: ContactInput) -> dict[str, str]:
    with db_session() as conn:
        if conn.execute("SELECT 1 FROM contacts WHERE lower(email) = ?", (payload.email,)).fetchone():
            raise HTTPException(status_code=409, detail="A contact with this email already exists.")
        contact_id = "contact_" + uuid.uuid4().hex
        conn.execute("INSERT INTO contacts (id, name, email, company, title) VALUES (?, ?, ?, ?, ?)",
                     (contact_id, payload.name, payload.email, payload.company.strip(), payload.title.strip()))
    return {"id": contact_id, "name": payload.name, "email": payload.email}


@router.get("/users")
def list_users() -> list[dict[str, Any]]:
    """List internal teammates for the viewer/ownership switcher."""
    with db_session() as conn:
        rows = conn.execute(
            "SELECT id, name, email, role FROM users ORDER BY name;"
        ).fetchall()
    return [dict(r) for r in rows]


@router.get("/contacts")
def list_contacts(viewer_user_id: str | None = Query(default=None)) -> list[dict[str, Any]]:
    """List all target contacts with profile state and raw source counts."""
    with db_session() as conn:
        rows = conn.execute(
            """
            SELECT
                c.*,
                COALESCE(cp.active_version, 0) AS active_version,
                COALESCE(cp.status, 'idle') AS status,
                cp.last_error,
                cp.updated_at,
                (
                    SELECT COUNT(*) FROM contact_email_links cel
                    JOIN emails e ON e.id = cel.email_id
                    WHERE cel.contact_id = c.id AND e.is_noise = 0
                ) AS email_count,
                (
                    SELECT COUNT(*) FROM meetings m WHERE m.contact_id = c.id
                ) AS meeting_count,
                (
                    SELECT COUNT(*) FROM contact_insights ci
                    WHERE ci.contact_id = c.id AND ci.deleted_at IS NULL
                      AND (ci.is_private = 0 OR ci.user_id = ? OR ? IS NULL OR ? = 'admin')
                ) AS insight_count
            FROM contacts c
            LEFT JOIN contact_profiles cp ON cp.contact_id = c.id
            ORDER BY c.id ASC;
            """, (viewer_user_id, viewer_user_id, viewer_user_id)
        ).fetchall()
    return [dict(r) for r in rows]


@router.get("/contacts/{contact_id}/profile")
def get_profile(
    contact_id: str,
    viewer_user_id: str | None = Query(default=None),
) -> dict[str, Any]:
    """Return the active profile for a contact with access-checked citations."""
    try:
        return get_contact_profile_view(contact_id, viewer_user_id=viewer_user_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/contacts/{contact_id}/refresh")
async def refresh_contact(
    contact_id: str,
    background: bool = Query(default=False),
) -> dict[str, Any]:
    """Trigger incremental extraction + synthesis for one contact."""
    with db_session() as conn:
        exists = conn.execute(
            "SELECT id FROM contacts WHERE id = ?;", (contact_id,)
        ).fetchone()
    if exists is None:
        raise HTTPException(status_code=404, detail=f"Contact '{contact_id}' not found.")

    if background:
        refresh_queue.enqueue_debounced(contact_id)
        return {"contact_id": contact_id, "queued": True}

    try:
        result = await refresh_queue.run_refresh_now(contact_id)
    except LLMError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    return {
        "contact_id": contact_id,
        "version": result.synthesis.version,
        "sources_total": result.extraction.sources_total,
        "cache_hits": result.extraction.cache_hits,
        "sources_extracted": result.extraction.sources_extracted,
        "sources_deleted": result.extraction.sources_deleted,
        "failed_sources": result.extraction.failed_sources,
        "stage1_tokens": result.extraction.token_usage.total_tokens,
        "stage2_tokens": result.synthesis.token_usage.total_tokens,
        "total_tokens": (
            result.extraction.token_usage.total_tokens
            + result.synthesis.token_usage.total_tokens
        ),
    }


@router.post("/contacts/refresh-all")
async def refresh_all_contacts() -> dict[str, Any]:
    """Generate or refresh profiles for all contacts sequentially."""
    with db_session() as conn:
        contact_ids = [
            r["id"] for r in conn.execute("SELECT id FROM contacts ORDER BY id;").fetchall()
        ]

    results: list[dict[str, Any]] = []
    for cid in contact_ids:
        try:
            res = await refresh_queue.run_refresh_now(cid)
            results.append(
                {
                    "contact_id": cid,
                    "status": "ok",
                    "version": res.synthesis.version,
                    "cache_hits": res.extraction.cache_hits,
                    "sources_extracted": res.extraction.sources_extracted,
                    "total_tokens": (
                        res.extraction.token_usage.total_tokens
                        + res.synthesis.token_usage.total_tokens
                    ),
                }
            )
        except LLMError as exc:
            results.append({"contact_id": cid, "status": "error", "error": str(exc)})

    return {"results": results}


@router.get("/sources/{source_type}/{source_id}")
def inspect_source(
    source_type: str,
    source_id: str,
    viewer_user_id: str | None = Query(default=None),
) -> dict[str, Any]:
    """Return raw source content for a citation, enforcing per-teammate access rules."""
    with db_session() as conn:
        if source_type == "email":
            row = conn.execute("SELECT * FROM emails WHERE id = ?;", (source_id,)).fetchone()
            if row is None:
                raise HTTPException(status_code=404, detail="Email not found.")
            owners = [
                r["user_id"]
                for r in conn.execute(
                    "SELECT user_id FROM email_mailboxes WHERE email_id = ? ORDER BY user_id;",
                    (source_id,),
                ).fetchall()
            ]
            allowed = _has_source_access(owners, viewer_user_id)
            return {
                "source_type": "email",
                "source_id": source_id,
                "restricted": not allowed,
                "owner_user_ids": owners,
                "title": row["subject"] if allowed else "Restricted Email",
                "subtitle": f"{row['from_name']} <{row['from_email']}> • {row['sent_at']}"
                if allowed
                else "Access restricted to mailbox owners",
                "content": (row["cleaned_body_text"] or row["body_text"])
                if allowed
                else "[Restricted source — this email is only in another teammate's mailbox.]",
                "raw_content": row["body_text"] if allowed else None,
            }

        if source_type == "transcript":
            meeting_id = source_id.split("__chunk_")[0]
            mtg = conn.execute("SELECT * FROM meetings WHERE id = ?;", (meeting_id,)).fetchone()
            if mtg is None:
                raise HTTPException(status_code=404, detail="Meeting transcript not found.")
            owners = json.loads(mtg["owner_user_ids_json"] or "[]")
            allowed = _has_source_access(owners, viewer_user_id)
            utterances = conn.execute(
                """
                SELECT speaker_name, speaker_user_id, text, start_time, end_time
                FROM meeting_transcripts
                WHERE meeting_id = ?
                ORDER BY ordinal ASC;
                """,
                (meeting_id,),
            ).fetchall()
            return {
                "source_type": "transcript",
                "source_id": source_id,
                "restricted": not allowed,
                "owner_user_ids": owners,
                "title": mtg["title"] if allowed else "Restricted Meeting Transcript",
                "subtitle": f"Started {mtg['started_at']}" if allowed else "Access restricted",
                "attendees": json.loads(mtg["attendees_json"] or "[]") if allowed else [],
                "utterances": [dict(u) for u in utterances] if allowed else [],
                "content": "\n".join(
                    f"[{u['start_time']} - {u['end_time']}] {u['speaker_name']}: {u['text']}"
                    for u in utterances
                )
                if allowed
                else "[Restricted source — meeting transcript owned by other teammates.]",
            }

        if source_type == "insight":
            ins = conn.execute(
                "SELECT * FROM contact_insights WHERE id = ?;", (source_id,)
            ).fetchone()
            if ins is None:
                raise HTTPException(status_code=404, detail="Insight note not found.")
            owners = [ins["user_id"]] if ins["is_private"] else ["*"]
            allowed = _has_source_access(owners, viewer_user_id)
            return {
                "source_type": "insight",
                "source_id": source_id,
                "restricted": not allowed,
                "owner_user_ids": owners,
                "title": f"{ins['kind']} by {ins['author_name']}"
                if allowed
                else "Restricted Private Note",
                "subtitle": ins["updated_at"],
                "content": ins["text"]
                if allowed
                else "[Restricted source — private teammate note.]",
                "deleted": ins["deleted_at"] is not None,
            }

    raise HTTPException(status_code=400, detail=f"Unsupported source_type '{source_type}'.")
