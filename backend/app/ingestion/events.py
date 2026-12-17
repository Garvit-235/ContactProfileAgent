"""Apply live CRM events (emails, transcripts, notes/feedback updates & deletions)."""

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.db import db_session


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def ingest_email_event(
    contact_id: str,
    email: dict[str, Any],
    mailbox_user_ids: list[str] | None = None,
    *,
    db_path: Path | None = None,
) -> str:
    """Insert or deduplicate an incoming email and link it to contact_id."""
    rfc_id = email.get("rfcMessageId") or f"<{uuid.uuid4().hex}@live.local>"
    raw_id = email.get("id") or f"eml_{uuid.uuid4().hex[:10]}"

    with db_session(db_path) as conn:
        existing = conn.execute(
            "SELECT id FROM emails WHERE rfc_message_id = ?;", (rfc_id,)
        ).fetchone()

        if existing:
            canonical_id = existing["id"]
        else:
            canonical_id = raw_id
            conn.execute(
                """
                INSERT INTO emails (
                    id, thread_id, rfc_message_id, from_email, from_name,
                    to_emails_json, cc_emails_json, subject, sent_at,
                    snippet, body_text, is_inbound, attachments_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    canonical_id,
                    email.get("threadId") or f"thr_{uuid.uuid4().hex[:8]}",
                    rfc_id,
                    email["fromEmail"],
                    email.get("fromName", email["fromEmail"]),
                    json.dumps(email.get("toEmails", [])),
                    json.dumps(email.get("ccEmails", [])),
                    email["subject"],
                    email.get("sentAt") or utc_now_iso(),
                    email.get("snippet", email["bodyText"][:100]),
                    email["bodyText"],
                    1 if email.get("isInbound", True) else 0,
                    json.dumps(email.get("attachments", [])),
                ),
            )

        owners = list(mailbox_user_ids or [])
        if email.get("mailboxUserId") and email["mailboxUserId"] not in owners:
            owners.append(email["mailboxUserId"])
        for uid in owners:
            conn.execute(
                """
                INSERT OR IGNORE INTO email_mailboxes (email_id, user_id, gmail_id)
                VALUES (?, ?, ?);
                """,
                (canonical_id, uid, email.get("gmailId", f"gm_live_{uuid.uuid4().hex[:6]}")),
            )

        conn.execute(
            """
            INSERT OR IGNORE INTO contact_email_links (contact_id, email_id)
            VALUES (?, ?);
            """,
            (contact_id, canonical_id),
        )

    return canonical_id


def ingest_transcript_event(
    contact_id: str,
    meeting: dict[str, Any],
    utterances: list[dict[str, Any]],
    *,
    db_path: Path | None = None,
) -> str:
    """Insert a meeting and its timestamped transcript utterances."""
    meeting_id = meeting.get("id") or f"mtg_{uuid.uuid4().hex[:10]}"

    with db_session(db_path) as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO meetings (
                id, contact_id, title, started_at, attendees_json, owner_user_ids_json
            )
            VALUES (?, ?, ?, ?, ?, ?);
            """,
            (
                meeting_id,
                contact_id,
                meeting["title"],
                meeting.get("startedAt") or utc_now_iso(),
                json.dumps(meeting.get("attendees", [])),
                json.dumps(meeting.get("ownerUserIds", [])),
            ),
        )

        for idx, utt in enumerate(utterances, start=1):
            conn.execute(
                """
                INSERT OR REPLACE INTO meeting_transcripts (
                    id, meeting_id, ordinal, participant_id, speaker_name,
                    speaker_user_id, text, start_time, end_time
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    utt.get("id") or f"tr_{uuid.uuid4().hex[:10]}",
                    meeting_id,
                    utt.get("ordinal", idx),
                    utt.get("participantId"),
                    utt["speakerName"],
                    utt.get("speakerUserId"),
                    utt["text"],
                    utt.get("startTime", "00:00:00"),
                    utt.get("endTime", "00:00:30"),
                ),
            )

    return meeting_id


def apply_staged_event(
    event_row: dict[str, Any], *, db_path: Path | None = None
) -> dict[str, Any]:
    """Apply one simulated_live_events row into SQLite and mark it applied."""
    event_type = event_row["event_type"]
    contact_id = event_row["contact_id"]
    payload = json.loads(event_row["payload_json"])

    if event_type == "EMAIL_ADDED":
        ingest_email_event(
            contact_id,
            payload["email"],
            payload.get("mailboxUserIds"),
            db_path=db_path,
        )
    elif event_type == "TRANSCRIPT_ADDED":
        ingest_transcript_event(
            contact_id,
            payload["meeting"],
            payload["utterances"],
            db_path=db_path,
        )
    elif event_type == "INSIGHT_ADDED":
        ins = payload["insight"]
        now = ins.get("createdAt") or utc_now_iso()
        with db_session(db_path) as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO contact_insights (
                    id, contact_id, user_id, author_name, kind, text,
                    is_private, created_at, updated_at, deleted_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL);
                """,
                (
                    ins.get("id") or f"ins_{uuid.uuid4().hex[:10]}",
                    contact_id,
                    ins["userId"],
                    ins["authorName"],
                    ins.get("kind", "NOTE"),
                    ins["text"],
                    1 if ins.get("isPrivate", False) else 0,
                    now,
                    now,
                ),
            )
    elif event_type == "INSIGHT_UPDATED":
        with db_session(db_path) as conn:
            conn.execute(
                """
                UPDATE contact_insights
                SET text = ?, updated_at = ?
                WHERE id = ? AND deleted_at IS NULL;
                """,
                (
                    payload["text"],
                    payload.get("updatedAt") or utc_now_iso(),
                    payload["insightId"],
                ),
            )
    elif event_type == "INSIGHT_DELETED":
        with db_session(db_path) as conn:
            conn.execute(
                """
                UPDATE contact_insights
                SET deleted_at = ?
                WHERE id = ?;
                """,
                (utc_now_iso(), payload["insightId"]),
            )
    else:
        raise ValueError(f"Unknown event_type: {event_type}")

    with db_session(db_path) as conn:
        conn.execute(
            "UPDATE simulated_live_events SET applied = 1 WHERE id = ?;",
            (event_row["id"],),
        )

    return {
        "event_id": event_row["id"],
        "seq": event_row["seq"],
        "event_type": event_type,
        "contact_id": contact_id,
        "description": event_row["description"],
    }
