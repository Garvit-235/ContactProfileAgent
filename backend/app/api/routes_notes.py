"""CRUD routes for teammate notes and feedback corrections (contactInsights)."""

import uuid
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app.agent.pipeline import _has_source_access
from app.agent.queue import refresh_queue
from app.db import db_session
from app.ingestion.events import utc_now_iso
from app.llm.base import LLMError

router = APIRouter(prefix="/api", tags=["insights"])


class CreateInsightRequest(BaseModel):
    user_id: str
    kind: Literal["NOTE", "FEEDBACK"] = "NOTE"
    text: str = Field(min_length=1)
    is_private: bool = False
    refresh_now: bool = True


class UpdateInsightRequest(BaseModel):
    text: str = Field(min_length=1)
    kind: Literal["NOTE", "FEEDBACK"] | None = None
    is_private: bool | None = None
    refresh_now: bool = True


@router.get("/contacts/{contact_id}/insights")
def list_insights(
    contact_id: str,
    viewer_user_id: str | None = Query(default=None),
) -> list[dict[str, Any]]:
    """List active notes and feedback visible to the viewer."""
    with db_session() as conn:
        rows = conn.execute(
            """
            SELECT * FROM contact_insights
            WHERE contact_id = ? AND deleted_at IS NULL
            ORDER BY created_at DESC;
            """,
            (contact_id,),
        ).fetchall()

    items: list[dict[str, Any]] = []
    for row in rows:
        owners = [row["user_id"]] if row["is_private"] else ["*"]
        allowed = _has_source_access(owners, viewer_user_id)
        if not allowed:
            continue
        item = dict(row)
        item["restricted"] = False
        items.append(item)
    return items


@router.post("/contacts/{contact_id}/insights")
async def create_insight(
    contact_id: str, payload: CreateInsightRequest
) -> dict[str, Any]:
    """Create a new NOTE or FEEDBACK and trigger incremental profile refresh."""
    with db_session() as conn:
        contact = conn.execute(
            "SELECT id FROM contacts WHERE id = ?;", (contact_id,)
        ).fetchone()
        if contact is None:
            raise HTTPException(status_code=404, detail="Contact not found.")

        user = conn.execute(
            "SELECT id, name FROM users WHERE id = ?;", (payload.user_id,)
        ).fetchone()
        if user is None:
            raise HTTPException(status_code=404, detail="User not found.")

        insight_id = f"ins_{uuid.uuid4().hex[:10]}"
        now = utc_now_iso()
        conn.execute(
            """
            INSERT INTO contact_insights (
                id, contact_id, user_id, author_name, kind, text,
                is_private, created_at, updated_at, deleted_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL);
            """,
            (
                insight_id,
                contact_id,
                user["id"],
                user["name"],
                payload.kind,
                payload.text.strip(),
                1 if payload.is_private else 0,
                now,
                now,
            ),
        )

    refresh_error: str | None = None
    if payload.refresh_now:
        try:
            await refresh_queue.run_refresh_now(contact_id)
        except LLMError as exc:
            refresh_error = str(exc)
    else:
        refresh_queue.enqueue_debounced(contact_id)

    return {
        "id": insight_id,
        "contact_id": contact_id,
        "refresh_error": refresh_error,
    }


@router.patch("/insights/{insight_id}")
async def update_insight(
    insight_id: str, payload: UpdateInsightRequest
) -> dict[str, Any]:
    """Edit an existing note/feedback and re-extract only that note."""
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM contact_insights WHERE id = ? AND deleted_at IS NULL;",
            (insight_id,),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Active insight not found.")

        new_kind = payload.kind or row["kind"]
        new_private = (
            (1 if payload.is_private else 0)
            if payload.is_private is not None
            else row["is_private"]
        )
        now = utc_now_iso()
        conn.execute(
            """
            UPDATE contact_insights
            SET text = ?, kind = ?, is_private = ?, updated_at = ?
            WHERE id = ?;
            """,
            (payload.text.strip(), new_kind, new_private, now, insight_id),
        )
        contact_id = row["contact_id"]

    refresh_error: str | None = None
    if payload.refresh_now:
        try:
            await refresh_queue.run_refresh_now(contact_id)
        except LLMError as exc:
            refresh_error = str(exc)
    else:
        refresh_queue.enqueue_debounced(contact_id)

    return {"id": insight_id, "contact_id": contact_id, "refresh_error": refresh_error}


@router.delete("/insights/{insight_id}")
async def delete_insight(
    insight_id: str,
    refresh_now: bool = Query(default=True),
) -> dict[str, Any]:
    """Soft-delete a note and remove its extracted claims before re-synthesizing."""
    with db_session() as conn:
        row = conn.execute(
            "SELECT contact_id FROM contact_insights WHERE id = ? AND deleted_at IS NULL;",
            (insight_id,),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Active insight not found.")

        contact_id = row["contact_id"]
        conn.execute(
            "UPDATE contact_insights SET deleted_at = ? WHERE id = ?;",
            (utc_now_iso(), insight_id),
        )

    refresh_error: str | None = None
    if refresh_now:
        try:
            await refresh_queue.run_refresh_now(contact_id)
        except LLMError as exc:
            refresh_error = str(exc)
    else:
        refresh_queue.enqueue_debounced(contact_id)

    return {"deleted": True, "id": insight_id, "contact_id": contact_id, "refresh_error": refresh_error}
