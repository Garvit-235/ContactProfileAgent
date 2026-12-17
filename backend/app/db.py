"""SQLite database initialization and connection helpers."""

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from app.config import settings


SCHEMA_SQL = """
PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;

-- 1. Internal CRM teammates
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    role TEXT NOT NULL
);

-- 2. Target client contacts to profile
CREATE TABLE IF NOT EXISTS contacts (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    email TEXT NOT NULL,
    company TEXT NOT NULL,
    title TEXT NOT NULL,
    phone TEXT DEFAULT ''
);

-- 3. Canonical emails (deduplicated by rfc_message_id)
CREATE TABLE IF NOT EXISTS emails (
    id TEXT PRIMARY KEY,
    thread_id TEXT NOT NULL,
    rfc_message_id TEXT NOT NULL UNIQUE,
    from_email TEXT NOT NULL,
    from_name TEXT NOT NULL,
    to_emails_json TEXT NOT NULL,
    cc_emails_json TEXT NOT NULL DEFAULT '[]',
    subject TEXT NOT NULL,
    sent_at TEXT NOT NULL,
    snippet TEXT NOT NULL DEFAULT '',
    body_text TEXT NOT NULL,
    cleaned_body_text TEXT,
    is_inbound INTEGER NOT NULL DEFAULT 1,
    attachments_json TEXT NOT NULL DEFAULT '[]',
    is_noise INTEGER NOT NULL DEFAULT 0
);

-- 4. Multi-mailbox ownership: maps one canonical email to each teammate's inbox
CREATE TABLE IF NOT EXISTS email_mailboxes (
    email_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    gmail_id TEXT NOT NULL,
    PRIMARY KEY (email_id, user_id),
    FOREIGN KEY (email_id) REFERENCES emails(id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

-- 5. Links stored emails to target contacts
CREATE TABLE IF NOT EXISTS contact_email_links (
    contact_id TEXT NOT NULL,
    email_id TEXT NOT NULL,
    PRIMARY KEY (contact_id, email_id),
    FOREIGN KEY (contact_id) REFERENCES contacts(id) ON DELETE CASCADE,
    FOREIGN KEY (email_id) REFERENCES emails(id) ON DELETE CASCADE
);

-- 6. Meetings & timestamped transcript utterances
CREATE TABLE IF NOT EXISTS meetings (
    id TEXT PRIMARY KEY,
    contact_id TEXT NOT NULL,
    title TEXT NOT NULL,
    started_at TEXT NOT NULL,
    attendees_json TEXT NOT NULL DEFAULT '[]',
    owner_user_ids_json TEXT NOT NULL DEFAULT '[]',
    FOREIGN KEY (contact_id) REFERENCES contacts(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS meeting_transcripts (
    id TEXT PRIMARY KEY,
    meeting_id TEXT NOT NULL,
    ordinal INTEGER NOT NULL,
    participant_id TEXT,
    speaker_name TEXT NOT NULL,
    speaker_user_id TEXT,
    text TEXT NOT NULL,
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL,
    FOREIGN KEY (meeting_id) REFERENCES meetings(id) ON DELETE CASCADE
);

-- 7. Teammate notes and feedback corrections
CREATE TABLE IF NOT EXISTS contact_insights (
    id TEXT PRIMARY KEY,
    contact_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    author_name TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('NOTE', 'FEEDBACK')),
    text TEXT NOT NULL,
    is_private INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deleted_at TEXT,
    FOREIGN KEY (contact_id) REFERENCES contacts(id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

-- 8. Staged follow-up events for live demo simulation
CREATE TABLE IF NOT EXISTS simulated_live_events (
    id TEXT PRIMARY KEY,
    seq INTEGER NOT NULL UNIQUE,
    event_type TEXT NOT NULL CHECK (
        event_type IN (
            'EMAIL_ADDED',
            'TRANSCRIPT_ADDED',
            'INSIGHT_ADDED',
            'INSIGHT_UPDATED',
            'INSIGHT_DELETED'
        )
    ),
    contact_id TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    payload_json TEXT NOT NULL,
    applied INTEGER NOT NULL DEFAULT 0
);

-- 9. Stage 1 Evidence Ledger: atomic claims cached per (source_type, source_id, content_hash)
CREATE TABLE IF NOT EXISTS extracted_claims (
    id TEXT PRIMARY KEY,
    contact_id TEXT NOT NULL,
    source_type TEXT NOT NULL CHECK (source_type IN ('email', 'transcript', 'insight')),
    source_id TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    category TEXT NOT NULL,
    claim_text TEXT NOT NULL,
    excerpt TEXT NOT NULL,
    speaker_label TEXT NOT NULL DEFAULT '',
    attribution_confidence TEXT NOT NULL,
    is_one_off_event INTEGER NOT NULL DEFAULT 0,
    source_timestamp TEXT NOT NULL,
    owner_user_ids_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    FOREIGN KEY (contact_id) REFERENCES contacts(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_claims_contact ON extracted_claims(contact_id);
CREATE INDEX IF NOT EXISTS idx_claims_source ON extracted_claims(source_type, source_id, content_hash);

-- 10. Stage 2 Profile State & Last-Known-Good Version History
CREATE TABLE IF NOT EXISTS contact_profiles (
    contact_id TEXT PRIMARY KEY,
    active_version INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'idle' CHECK (status IN ('idle', 'processing', 'error')),
    last_error TEXT,
    updated_at TEXT,
    FOREIGN KEY (contact_id) REFERENCES contacts(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS profile_versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    contact_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    profile_json TEXT NOT NULL,
    token_usage_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    UNIQUE (contact_id, version),
    FOREIGN KEY (contact_id) REFERENCES contacts(id) ON DELETE CASCADE
);
"""


def get_connection(db_path: Path | None = None) -> sqlite3.Connection:
    """Open a SQLite connection configured with row factory and foreign keys."""
    target = db_path or settings.resolved_db_path
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


@contextmanager
def db_session(db_path: Path | None = None) -> Iterator[sqlite3.Connection]:
    """Context manager that commits on success and rolls back on exception."""
    conn = get_connection(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: Path | None = None) -> None:
    """Create all database tables and indexes if they do not exist."""
    target = db_path or settings.resolved_db_path
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target))
    try:
        conn.executescript(SCHEMA_SQL)
        cols = {
            row[1]
            for row in conn.execute("PRAGMA table_info(extracted_claims);").fetchall()
        }
        if "is_one_off_event" not in cols:
            conn.execute(
                "ALTER TABLE extracted_claims ADD COLUMN is_one_off_event INTEGER NOT NULL DEFAULT 0;"
            )
        conn.commit()
    finally:
        conn.close()
