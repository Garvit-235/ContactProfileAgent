"""Verification tests for Chunk 3: Stage 0 deterministic hygiene and noise filtering."""

from pathlib import Path

from app.ingestion.cleaner import (
    chunk_meeting_transcript,
    clean_email_body,
    is_noise_email,
)
from app.ingestion.hygiene import prepare_contact_sources
from app.ingestion.loader import load_dataset_into_db
from data.generate_dataset import build_synthetic_dataset


def test_clean_email_body_strips_noise_and_quoted_chains() -> None:
    raw = (
        "[EXTERNAL] Caution: external sender.\n\n"
        "Hi Sarah,\n\n"
        "We need SOC2 Type II audit logs before Q1.\n\n"
        "Sent from my iPhone\n\n"
        "--\n"
        "CONFIDENTIALITY NOTICE: This message is privileged.\n\n"
        "On Mon, Sep 14, 2026 at 8:15 AM Sarah Jenkins wrote:\n"
        "> Old quoted question\n"
        "> More old text"
    )
    cleaned = clean_email_body(raw)
    assert "[EXTERNAL]" not in cleaned
    assert "Sent from my iPhone" not in cleaned
    assert "CONFIDENTIALITY NOTICE" not in cleaned
    assert "Old quoted question" not in cleaned
    assert "We need SOC2 Type II audit logs before Q1." in cleaned


def test_is_noise_email_catches_ooo_calendar_and_noreply() -> None:
    assert is_noise_email("Automatic reply: Q4", "liam@acme.com", "I am out of office.")[0]
    assert is_noise_email(
        "Accepted: Sync", "calendar-notification@google.com", "BEGIN:VCALENDAR\nEND:VCALENDAR"
    )[0]
    assert is_noise_email("Invoice ready", "noreply@aws.com", "Your bill is $10")[0]
    assert not is_noise_email("Re: Security checklist", "elena@finscale.io", "Please see attached.")[0]


def test_chunk_meeting_transcript_respects_boundaries_and_speaker_tags() -> None:
    utterances = [
        {
            "ordinal": 1,
            "speaker_name": "Sarah Jenkins",
            "speaker_user_id": "usr_sarah",
            "text": "Welcome to the call.",
            "start_time": "00:00:05",
            "end_time": "00:00:10",
        },
        {
            "ordinal": 2,
            "speaker_name": "ConfRoom-3B",
            "speaker_user_id": None,
            "text": "What happens if procurement freezes in December?",
            "start_time": "00:00:12",
            "end_time": "00:00:25",
        },
    ]
    chunks = chunk_meeting_transcript(
        meeting_id="mtg_1",
        title="Arch Sync",
        started_at="2026-11-17T18:00:00Z",
        attendees=["Elena", "Sarah"],
        utterances=utterances,
        max_chars=120,
    )
    assert len(chunks) == 2
    assert "(verified_teammate)" in chunks[0].formatted_text
    assert "(unverified_label)" in chunks[1].formatted_text


def test_prepare_contact_sources_filters_noise_and_reduces_chars(tmp_path: Path) -> None:
    db_file = tmp_path / "hygiene_test.db"
    load_dataset_into_db(build_synthetic_dataset(), db_path=db_file, reset=True)

    elena_report = prepare_contact_sources("cnt_elena", db_path=db_file)
    assert elena_report.linked_emails_total == 6  # deduplicated from 7 links
    assert elena_report.noise_emails_skipped == 1  # eml_elena_cal
    assert elena_report.relevant_emails_kept == 5
    assert elena_report.transcript_chunks >= 1
    assert elena_report.active_insights == 3
    assert elena_report.cleaned_email_chars < elena_report.raw_email_chars

    # Verify multi-mailbox owners survived deduplication
    multi_owner = [i for i in elena_report.items if i.source_id == "eml_elena_2a"][0]
    assert multi_owner.owner_user_ids == ["usr_marcus", "usr_sarah"]

    liam_report = prepare_contact_sources("cnt_liam", db_path=db_file)
    assert liam_report.noise_emails_skipped == 1  # eml_liam_ooo
    assert liam_report.relevant_emails_kept == 2
