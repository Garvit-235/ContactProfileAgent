"""Stage 0 hygiene runner: prepares cleaned, deduplicated source items for a contact."""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from app.db import db_session
from app.ingestion.cleaner import (
    clean_email_body,
    chunk_meeting_transcript,
    compute_content_hash,
    is_noise_email,
)


@dataclass(frozen=True)
class CleanedSourceItem:
    """Normalized source item ready for Stage 1 claim extraction."""

    contact_id: str
    source_type: Literal["email", "transcript", "insight"]
    source_id: str
    content_hash: str
    source_timestamp: str
    owner_user_ids: list[str]
    is_private: bool
    cleaned_text: str
    metadata: dict[str, object]


@dataclass(frozen=True)
class HygieneReport:
    """Metrics showing noise filtered and character reduction before LLM calls."""

    contact_id: str
    linked_emails_total: int
    noise_emails_skipped: int
    relevant_emails_kept: int
    transcript_chunks: int
    active_insights: int
    raw_email_chars: int
    cleaned_email_chars: int
    items: list[CleanedSourceItem]


def prepare_contact_sources(
    contact_id: str,
    *,
    db_path: Path | None = None,
) -> HygieneReport:
    """Clean linked emails, chunk transcripts, and gather active notes for one contact."""
    items: list[CleanedSourceItem] = []
    linked_total = 0
    noise_skipped = 0
    relevant_kept = 0
    raw_chars = 0
    cleaned_chars = 0
    transcript_chunk_count = 0

    with db_session(db_path) as conn:
        # 1. Linked emails (unlinked background noise emails are never fetched)
        email_rows = conn.execute(
            """
            SELECT e.*
            FROM emails e
            JOIN contact_email_links cel ON cel.email_id = e.id
            WHERE cel.contact_id = ?
            ORDER BY e.sent_at ASC;
            """,
            (contact_id,),
        ).fetchall()

        for row in email_rows:
            linked_total += 1
            raw_body = row["body_text"] or ""
            raw_chars += len(raw_body)

            noisy, noise_reason = is_noise_email(
                row["subject"], row["from_email"], raw_body
            )
            cleaned_body = "" if noisy else clean_email_body(raw_body)

            if not noisy and not cleaned_body:
                noisy = True
                noise_reason = "empty_after_cleaning"

            conn.execute(
                """
                UPDATE emails
                SET cleaned_body_text = ?, is_noise = ?
                WHERE id = ?;
                """,
                (cleaned_body, 1 if noisy else 0, row["id"]),
            )

            if noisy:
                noise_skipped += 1
                continue

            relevant_kept += 1
            cleaned_chars += len(cleaned_body)

            owner_rows = conn.execute(
                "SELECT user_id FROM email_mailboxes WHERE email_id = ? ORDER BY user_id;",
                (row["id"],),
            ).fetchall()
            owner_ids = [r["user_id"] for r in owner_rows]

            to_list = json.loads(row["to_emails_json"] or "[]")
            cc_list = json.loads(row["cc_emails_json"] or "[]")
            formatted_email = (
                f"Email Subject: {row['subject']}\n"
                f"From: {row['from_name']} <{row['from_email']}>\n"
                f"To: {', '.join(to_list)}\n"
                f"CC: {', '.join(cc_list) if cc_list else 'None'}\n"
                f"Sent: {row['sent_at']}\n\n"
                f"{cleaned_body}"
            )

            items.append(
                CleanedSourceItem(
                    contact_id=contact_id,
                    source_type="email",
                    source_id=row["id"],
                    content_hash=compute_content_hash(formatted_email),
                    source_timestamp=row["sent_at"],
                    owner_user_ids=owner_ids,
                    is_private=False,  # Access controlled via email_mailboxes owners
                    cleaned_text=formatted_email,
                    metadata={
                        "subject": row["subject"],
                        "from_email": row["from_email"],
                        "from_name": row["from_name"],
                        "is_inbound": bool(row["is_inbound"]),
                    },
                )
            )

        # 2. Meeting transcripts
        meeting_rows = conn.execute(
            """
            SELECT * FROM meetings
            WHERE contact_id = ?
            ORDER BY started_at ASC;
            """,
            (contact_id,),
        ).fetchall()

        for mtg in meeting_rows:
            utterances = conn.execute(
                """
                SELECT * FROM meeting_transcripts
                WHERE meeting_id = ?
                ORDER BY ordinal ASC;
                """,
                (mtg["id"],),
            ).fetchall()

            attendees = json.loads(mtg["attendees_json"] or "[]")
            owners = json.loads(mtg["owner_user_ids_json"] or "[]")
            chunks = chunk_meeting_transcript(
                meeting_id=mtg["id"],
                title=mtg["title"],
                started_at=mtg["started_at"],
                attendees=attendees,
                utterances=[dict(u) for u in utterances],
            )
            transcript_chunk_count += len(chunks)

            for chunk in chunks:
                items.append(
                    CleanedSourceItem(
                        contact_id=contact_id,
                        source_type="transcript",
                        source_id=chunk.chunk_id,
                        content_hash=chunk.content_hash,
                        source_timestamp=mtg["started_at"],
                        owner_user_ids=owners,
                        is_private=False,
                        cleaned_text=chunk.formatted_text,
                        metadata={
                            "meeting_id": mtg["id"],
                            "title": mtg["title"],
                            "start_time": chunk.start_time,
                            "end_time": chunk.end_time,
                        },
                    )
                )

        # 3. Active (non-deleted) teammate notes & feedback
        insight_rows = conn.execute(
            """
            SELECT * FROM contact_insights
            WHERE contact_id = ? AND deleted_at IS NULL
            ORDER BY created_at ASC;
            """,
            (contact_id,),
        ).fetchall()

        for ins in insight_rows:
            formatted_insight = (
                f"Teammate {ins['kind']} by {ins['author_name']} "
                f"({ins['updated_at']}):\n{ins['text']}"
            )
            items.append(
                CleanedSourceItem(
                    contact_id=contact_id,
                    source_type="insight",
                    source_id=ins["id"],
                    content_hash=compute_content_hash(formatted_insight),
                    source_timestamp=ins["updated_at"],
                    owner_user_ids=[ins["user_id"]],
                    is_private=bool(ins["is_private"]),
                    cleaned_text=formatted_insight,
                    metadata={
                        "kind": ins["kind"],
                        "author_name": ins["author_name"],
                        "user_id": ins["user_id"],
                    },
                )
            )

    return HygieneReport(
        contact_id=contact_id,
        linked_emails_total=linked_total,
        noise_emails_skipped=noise_skipped,
        relevant_emails_kept=relevant_kept,
        transcript_chunks=transcript_chunk_count,
        active_insights=len(insight_rows),
        raw_email_chars=raw_chars,
        cleaned_email_chars=cleaned_chars,
        items=items,
    )
