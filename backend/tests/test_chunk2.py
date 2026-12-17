"""Verification tests for Chunk 2: synthetic dataset generator and SQLite seeder."""

from pathlib import Path

from app.db import db_session
from app.ingestion.loader import load_dataset_into_db
from data.generate_dataset import build_synthetic_dataset


def test_dataset_contains_required_entities_and_edge_cases() -> None:
    dataset = build_synthetic_dataset()

    assert len(dataset["users"]) >= 3
    assert len(dataset["contacts"]) >= 3
    assert len(dataset["simulatedLiveEvents"]) >= 5

    # Verify all 5 event types are covered
    event_types = {e["eventType"] for e in dataset["simulatedLiveEvents"]}
    assert event_types == {
        "EMAIL_ADDED",
        "TRANSCRIPT_ADDED",
        "INSIGHT_ADDED",
        "INSIGHT_UPDATED",
        "INSIGHT_DELETED",
    }

    # Verify uneven history depth across the 3 contacts
    link_counts: dict[str, int] = {}
    for link in dataset["contactEmailLinks"]:
        cid = link["contactId"]
        link_counts[cid] = link_counts.get(cid, 0) + 1
    assert link_counts["cnt_elena"] > link_counts["cnt_liam"] > link_counts["cnt_maya"]


def test_loader_deduplicates_multi_mailbox_emails_and_preserves_owners(tmp_path: Path) -> None:
    db_file = tmp_path / "seed_test.db"
    dataset = build_synthetic_dataset()

    stats = load_dataset_into_db(dataset, db_path=db_file, reset=True)
    # 14 raw email payloads (eml_elena_2a and eml_elena_2b share <msg-elena-002@finscale.io>)
    assert stats["raw_emails_seen"] == 14
    assert stats["canonical_emails_stored"] == 13

    with db_session(db_file) as conn:
        # Both Sarah and Marcus should own the single canonical email eml_elena_2a
        owners = conn.execute(
            """
            SELECT user_id FROM email_mailboxes
            WHERE email_id = 'eml_elena_2a'
            ORDER BY user_id;
            """
        ).fetchall()
        assert [r["user_id"] for r in owners] == ["usr_marcus", "usr_sarah"]

        # Background noise emails exist in emails but are NOT linked to any target contact
        unlinked = conn.execute(
            """
            SELECT e.id FROM emails e
            LEFT JOIN contact_email_links cel ON e.id = cel.email_id
            WHERE cel.email_id IS NULL;
            """
        ).fetchall()
        assert {r["id"] for r in unlinked} == {"eml_noise_1", "eml_noise_2", "eml_noise_3"}

        # Unverified transcript speakers have NULL speaker_user_id
        unverified = conn.execute(
            """
            SELECT speaker_name FROM meeting_transcripts
            WHERE speaker_user_id IS NULL;
            """
        ).fetchall()
        speaker_names = {r["speaker_name"] for r in unverified}
        assert "ConfRoom-3B" in speaker_names
        assert "Speaker 2" in speaker_names


def test_loader_reset_is_idempotent(tmp_path: Path) -> None:
    db_file = tmp_path / "idempotent_test.db"
    dataset = build_synthetic_dataset()

    first = load_dataset_into_db(dataset, db_path=db_file, reset=True)
    second = load_dataset_into_db(dataset, db_path=db_file, reset=True)

    assert first == second
