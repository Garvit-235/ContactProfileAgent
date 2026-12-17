"""Load synthetic CRM JSON into SQLite with rfcMessageId mailbox deduplication."""

import json
from pathlib import Path
from typing import Any

from app.db import db_session, init_db
from data.generate_dataset import DEFAULT_OUTPUT_PATH, build_synthetic_dataset, write_dataset


CLEAR_TABLES_ORDER = [
    "profile_versions",
    "contact_profiles",
    "extracted_claims",
    "simulated_live_events",
    "contact_insights",
    "meeting_transcripts",
    "meetings",
    "contact_email_links",
    "email_mailboxes",
    "emails",
    "contacts",
    "users",
]


def load_dataset_into_db(
    dataset: dict[str, Any],
    *,
    db_path: Path | None = None,
    reset: bool = True,
) -> dict[str, int]:
    """Seed SQLite from a CRM dataset dictionary, deduplicating multi-mailbox emails."""
    init_db(db_path)

    raw_emails_seen = 0
    canonical_emails_stored = 0

    with db_session(db_path) as conn:
        if reset:
            for table in CLEAR_TABLES_ORDER:
                conn.execute(f"DELETE FROM {table};")

        for user in dataset.get("users", []):
            conn.execute(
                """
                INSERT OR REPLACE INTO users (id, name, email, role)
                VALUES (?, ?, ?, ?);
                """,
                (user["id"], user["name"], user["email"], user["role"]),
            )

        for contact in dataset.get("contacts", []):
            conn.execute(
                """
                INSERT OR REPLACE INTO contacts (id, name, email, company, title, phone)
                VALUES (?, ?, ?, ?, ?, ?);
                """,
                (
                    contact["id"],
                    contact["name"],
                    contact["email"],
                    contact["company"],
                    contact["title"],
                    contact.get("phone", ""),
                ),
            )
            conn.execute(
                """
                INSERT OR IGNORE INTO contact_profiles (contact_id, active_version, status)
                VALUES (?, 0, 'idle');
                """,
                (contact["id"],),
            )

        # Deduplicate emails by rfcMessageId while preserving every teammate mailbox link.
        rfc_to_canonical_id: dict[str, str] = {}
        raw_id_to_canonical_id: dict[str, str] = {}

        # Pre-populate map if loading incrementally without reset
        existing_rows = conn.execute(
            "SELECT id, rfc_message_id FROM emails;"
        ).fetchall()
        for row in existing_rows:
            rfc_to_canonical_id[row["rfc_message_id"]] = row["id"]

        for email in dataset.get("emails", []):
            raw_emails_seen += 1
            rfc_id = email["rfcMessageId"]
            raw_id = email["id"]

            if rfc_id in rfc_to_canonical_id:
                canonical_id = rfc_to_canonical_id[rfc_id]
                raw_id_to_canonical_id[raw_id] = canonical_id
            else:
                canonical_id = raw_id
                rfc_to_canonical_id[rfc_id] = canonical_id
                raw_id_to_canonical_id[raw_id] = canonical_id
                canonical_emails_stored += 1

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
                        email["threadId"],
                        rfc_id,
                        email["fromEmail"],
                        email["fromName"],
                        json.dumps(email.get("toEmails", [])),
                        json.dumps(email.get("ccEmails", [])),
                        email["subject"],
                        email["sentAt"],
                        email.get("snippet", ""),
                        email["bodyText"],
                        1 if email.get("isInbound", True) else 0,
                        json.dumps(email.get("attachments", [])),
                    ),
                )

            if email.get("mailboxUserId"):
                conn.execute(
                    """
                    INSERT OR IGNORE INTO email_mailboxes (email_id, user_id, gmail_id)
                    VALUES (?, ?, ?);
                    """,
                    (canonical_id, email["mailboxUserId"], email.get("gmailId", "")),
                )

        for mb in dataset.get("emailMailboxes", []):
            canonical_id = raw_id_to_canonical_id.get(mb["emailId"], mb["emailId"])
            conn.execute(
                """
                INSERT OR IGNORE INTO email_mailboxes (email_id, user_id, gmail_id)
                VALUES (?, ?, ?);
                """,
                (canonical_id, mb["userId"], mb.get("gmailId", "")),
            )

        for link in dataset.get("contactEmailLinks", []):
            canonical_id = raw_id_to_canonical_id.get(link["emailId"], link["emailId"])
            conn.execute(
                """
                INSERT OR IGNORE INTO contact_email_links (contact_id, email_id)
                VALUES (?, ?);
                """,
                (link["contactId"], canonical_id),
            )

        for meeting in dataset.get("meetings", []):
            conn.execute(
                """
                INSERT OR REPLACE INTO meetings (
                    id, contact_id, title, started_at, attendees_json, owner_user_ids_json
                )
                VALUES (?, ?, ?, ?, ?, ?);
                """,
                (
                    meeting["id"],
                    meeting["contactId"],
                    meeting["title"],
                    meeting["startedAt"],
                    json.dumps(meeting.get("attendees", [])),
                    json.dumps(meeting.get("ownerUserIds", [])),
                ),
            )

        for utt in dataset.get("meetingTranscripts", []):
            conn.execute(
                """
                INSERT OR REPLACE INTO meeting_transcripts (
                    id, meeting_id, ordinal, participant_id, speaker_name,
                    speaker_user_id, text, start_time, end_time
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    utt["id"],
                    utt["meetingId"],
                    utt["ordinal"],
                    utt.get("participantId"),
                    utt["speakerName"],
                    utt.get("speakerUserId"),
                    utt["text"],
                    utt["startTime"],
                    utt["endTime"],
                ),
            )

        for insight in dataset.get("contactInsights", []):
            conn.execute(
                """
                INSERT OR REPLACE INTO contact_insights (
                    id, contact_id, user_id, author_name, kind, text,
                    is_private, created_at, updated_at, deleted_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    insight["id"],
                    insight["contactId"],
                    insight["userId"],
                    insight["authorName"],
                    insight["kind"],
                    insight["text"],
                    1 if insight.get("isPrivate", False) else 0,
                    insight["createdAt"],
                    insight.get("updatedAt", insight["createdAt"]),
                    insight.get("deletedAt"),
                ),
            )

        for evt in dataset.get("simulatedLiveEvents", []):
            conn.execute(
                """
                INSERT OR REPLACE INTO simulated_live_events (
                    id, seq, event_type, contact_id, description, payload_json, applied
                )
                VALUES (?, ?, ?, ?, ?, ?, 0);
                """,
                (
                    evt["id"],
                    evt["seq"],
                    evt["eventType"],
                    evt["contactId"],
                    evt.get("description", ""),
                    json.dumps(evt["payload"]),
                ),
            )

        mailbox_count = conn.execute(
            "SELECT COUNT(*) AS c FROM email_mailboxes;"
        ).fetchone()["c"]

    return {
        "users": len(dataset.get("users", [])),
        "contacts": len(dataset.get("contacts", [])),
        "raw_emails_seen": raw_emails_seen,
        "canonical_emails_stored": canonical_emails_stored,
        "mailbox_links": mailbox_count,
        "meetings": len(dataset.get("meetings", [])),
        "transcript_utterances": len(dataset.get("meetingTranscripts", [])),
        "insights": len(dataset.get("contactInsights", [])),
        "live_events": len(dataset.get("simulatedLiveEvents", [])),
    }


def seed_from_file(
    json_path: Path = DEFAULT_OUTPUT_PATH,
    *,
    db_path: Path | None = None,
    reset: bool = True,
) -> dict[str, int]:
    """Generate the synthetic JSON if absent, then load it into SQLite."""
    if not json_path.exists():
        write_dataset(json_path)
    dataset = json.loads(json_path.read_text(encoding="utf-8"))
    return load_dataset_into_db(dataset, db_path=db_path, reset=reset)


if __name__ == "__main__":
    write_dataset(DEFAULT_OUTPUT_PATH)
    summary = seed_from_file(DEFAULT_OUTPUT_PATH, reset=True)
    print("Seeded SQLite database:", json.dumps(summary, indent=2))
