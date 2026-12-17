"""End-to-end profile refresh orchestrator and citation-resolved profile reader."""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.agent.extractor import ExtractionSummary, extract_claims_for_contact
from app.agent.schemas import ContactProfileData
from app.agent.synthesizer import SynthesisResult, synthesize_profile_for_contact
from app.db import db_session
from app.llm.base import LLMError, LLMProvider


@dataclass
class RefreshResult:
    """Combined Stage 1 + Stage 2 result for a contact refresh."""

    extraction: ExtractionSummary
    synthesis: SynthesisResult


async def refresh_contact_profile(
    contact_id: str,
    provider: LLMProvider,
    *,
    db_path: Path | None = None,
) -> RefreshResult:
    """Run Stage 0 hygiene -> Stage 1 incremental extraction -> Stage 2 synthesis."""
    with db_session(db_path) as conn:
        conn.execute(
            """
            INSERT INTO contact_profiles (contact_id, active_version, status)
            VALUES (?, 0, 'processing')
            ON CONFLICT(contact_id) DO UPDATE SET status = 'processing';
            """,
            (contact_id,),
        )

    try:
        extraction = await extract_claims_for_contact(
            contact_id, provider, db_path=db_path
        )

        # If every active source failed extraction and no cached claims exist, abort cleanly
        with db_session(db_path) as conn:
            claim_count = conn.execute(
                "SELECT COUNT(*) AS c FROM extracted_claims WHERE contact_id = ?;",
                (contact_id,),
            ).fetchone()["c"]

        if extraction.failed_sources and claim_count == 0:
            raise LLMError(
                f"All sources failed extraction: {extraction.failed_sources}"
            )

        synthesis = await synthesize_profile_for_contact(
            contact_id,
            provider,
            db_path=db_path,
            stage1_usage=extraction.token_usage,
        )

        # Surface partial Stage 1 warnings without breaking the active profile
        if extraction.failed_sources:
            with db_session(db_path) as conn:
                conn.execute(
                    "UPDATE contact_profiles SET last_error = ? WHERE contact_id = ?;",
                    (
                        f"Partial warning: failed to extract {list(extraction.failed_sources.keys())}",
                        contact_id,
                    ),
                )

        return RefreshResult(extraction=extraction, synthesis=synthesis)

    except Exception as exc:
        with db_session(db_path) as conn:
            conn.execute(
                """
                UPDATE contact_profiles
                SET status = 'error', last_error = ?
                WHERE contact_id = ?;
                """,
                (str(exc), contact_id),
            )
        raise


def _has_source_access(owner_user_ids: list[str], viewer_user_id: str | None) -> bool:
    """Return True if viewer_user_id may inspect the raw source excerpt."""
    if not viewer_user_id or viewer_user_id == "admin":
        return True
    if "*" in owner_user_ids:
        return True
    return viewer_user_id in owner_user_ids


def get_contact_profile_view(
    contact_id: str,
    *,
    viewer_user_id: str | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Load the active profile version and resolved citation metadata (with access redaction)."""
    with db_session(db_path) as conn:
        contact_row = conn.execute(
            "SELECT * FROM contacts WHERE id = ?;", (contact_id,)
        ).fetchone()
        if contact_row is None:
            raise ValueError(f"Contact '{contact_id}' not found.")

        state_row = conn.execute(
            "SELECT * FROM contact_profiles WHERE contact_id = ?;",
            (contact_id,),
        ).fetchone()

        active_version = int(state_row["active_version"]) if state_row else 0
        status = state_row["status"] if state_row else "idle"
        last_error = state_row["last_error"] if state_row else None
        updated_at = state_row["updated_at"] if state_row else None

        profile_data: dict[str, Any] | None = None
        token_usage: dict[str, Any] = {}

        if active_version > 0:
            ver_row = conn.execute(
                """
                SELECT profile_json, token_usage_json, created_at
                FROM profile_versions
                WHERE contact_id = ? AND version = ?;
                """,
                (contact_id, active_version),
            ).fetchone()
            if ver_row:
                profile_data = ContactProfileData.model_validate_json(
                    ver_row["profile_json"]
                ).model_dump()
                token_usage = json.loads(ver_row["token_usage_json"] or "{}")

        claim_rows = conn.execute(
            """
            SELECT * FROM extracted_claims
            WHERE contact_id = ?
            ORDER BY source_timestamp ASC, id ASC;
            """,
            (contact_id,),
        ).fetchall()

    citations: dict[str, dict[str, Any]] = {}
    for row in claim_rows:
        owners = json.loads(row["owner_user_ids_json"] or "[]")
        allowed = _has_source_access(owners, viewer_user_id)
        citations[row["id"]] = {
            "claim_id": row["id"],
            "source_type": row["source_type"],
            "source_id": row["source_id"],
            "category": row["category"],
            "claim_text": row["claim_text"],
            "excerpt": row["excerpt"]
            if allowed
            else "[Restricted source — owned by teammate(s) with mailbox/note access]",
            "speaker_label": row["speaker_label"],
            "attribution_confidence": row["attribution_confidence"],
            "is_one_off_event": bool(row["is_one_off_event"]),
            "source_timestamp": row["source_timestamp"],
            "restricted": not allowed,
            "owner_user_ids": owners,
        }

    return {
        "contact": dict(contact_row),
        "active_version": active_version,
        "status": status,
        "last_error": last_error,
        "updated_at": updated_at,
        "profile": profile_data,
        "token_usage": token_usage,
        "citations": citations,
        "claims_count": len(citations),
    }
