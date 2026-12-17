"""Verification tests for Chunk 4: Stage 1 incremental claim extraction and caching."""

import asyncio
import json
from pathlib import Path

from app.agent.extractor import extract_claims_for_contact
from app.db import db_session
from app.ingestion.loader import load_dataset_into_db
from app.llm.mock import MockLLMProvider
from data.generate_dataset import build_synthetic_dataset


def _mock_claim_responder(_schema, _sys: str, user_prompt: str) -> str:
    """Return deterministic, schema-valid claims tailored to the source snippet."""
    is_unverified = "(unverified_label)" in user_prompt
    is_private = "Private AE note" in user_prompt
    return json.dumps(
        {
            "claims": [
                {
                    "category": "goal_priority",
                    "claim_text": "Claim extracted from source.",
                    "excerpt": user_prompt.splitlines()[-2][:60],
                    "speaker_label": "Speaker 2" if is_unverified else "Maya Lin",
                    "attribution_confidence": "unverified_speaker"
                    if is_unverified
                    else ("colleague_note" if is_private else "direct_contact"),
                    "is_one_off_event": False,
                }
            ]
        }
    )


def test_incremental_cache_hits_on_repeat_run(tmp_path: Path) -> None:
    db_file = tmp_path / "extract_cache.db"
    load_dataset_into_db(build_synthetic_dataset(), db_path=db_file, reset=True)

    provider = MockLLMProvider(custom_responder=_mock_claim_responder)

    # First run on Maya (1 email + 1 note = 2 sources)
    first = asyncio.run(extract_claims_for_contact("cnt_maya", provider, db_path=db_file))
    assert first.sources_total == 2
    assert first.sources_extracted == 2
    assert first.cache_hits == 0
    assert first.claims_inserted == 2
    assert provider.call_count == 2

    # Second run with no data changes -> 100% cache hit, 0 LLM calls!
    second = asyncio.run(extract_claims_for_contact("cnt_maya", provider, db_path=db_file))
    assert second.sources_total == 2
    assert second.cache_hits == 2
    assert second.sources_extracted == 0
    assert second.token_usage.total_tokens == 0
    assert provider.call_count == 2


def test_note_edit_reextracts_only_edited_note_and_delete_uses_zero_tokens(
    tmp_path: Path,
) -> None:
    db_file = tmp_path / "extract_edit_delete.db"
    load_dataset_into_db(build_synthetic_dataset(), db_path=db_file, reset=True)

    provider = MockLLMProvider(custom_responder=_mock_claim_responder)

    # Initial extraction for Elena (5 emails + 1 transcript chunk + 3 notes = 9 sources)
    first = asyncio.run(extract_claims_for_contact("cnt_elena", provider, db_path=db_file))
    assert first.sources_extracted == 9
    calls_after_init = provider.call_count

    # Edit ONE note -> only 1 source should be re-extracted
    with db_session(db_file) as conn:
        conn.execute(
            """
            UPDATE contact_insights
            SET text = 'Updated note: Elena prefers Terraform modules.', updated_at = '2026-12-16T10:00:00Z'
            WHERE id = 'ins_elena_1';
            """
        )

    after_edit = asyncio.run(extract_claims_for_contact("cnt_elena", provider, db_path=db_file))
    assert after_edit.sources_extracted == 1
    assert after_edit.cache_hits == 8
    assert provider.call_count == calls_after_init + 1

    # Soft-delete ins_elena_rumor -> 0 LLM calls, claims removed cleanly
    with db_session(db_file) as conn:
        conn.execute(
            """
            UPDATE contact_insights
            SET deleted_at = '2026-12-16T11:00:00Z'
            WHERE id = 'ins_elena_rumor';
            """
        )

    after_delete = asyncio.run(extract_claims_for_contact("cnt_elena", provider, db_path=db_file))
    assert after_delete.sources_deleted == 1
    assert after_delete.sources_extracted == 0
    assert provider.call_count == calls_after_init + 1

    with db_session(db_file) as conn:
        remaining = conn.execute(
            "SELECT COUNT(*) AS c FROM extracted_claims WHERE source_id = 'ins_elena_rumor';"
        ).fetchone()["c"]
        assert remaining == 0


def test_private_note_ownership_and_partial_failure_isolation(tmp_path: Path) -> None:
    db_file = tmp_path / "extract_fail.db"
    load_dataset_into_db(build_synthetic_dataset(), db_path=db_file, reset=True)

    # Insert a private note for Maya
    with db_session(db_file) as conn:
        conn.execute(
            """
            INSERT INTO contact_insights (
                id, contact_id, user_id, author_name, kind, text, is_private, created_at, updated_at
            )
            VALUES (
                'ins_maya_priv', 'cnt_maya', 'usr_sarah', 'Sarah Jenkins',
                'NOTE', 'Private AE note: budget flexibility up to 15%.', 1,
                '2026-12-10T10:00:00Z', '2026-12-10T10:00:00Z'
            );
            """
        )

    def fail_on_email(schema, sys_inst: str, prompt: str) -> str:
        if "Source Type" in prompt or "Source ID: eml_maya_1" in prompt:
            return "{broken json"
        return _mock_claim_responder(schema, sys_inst, prompt)

    provider = MockLLMProvider(max_retries=0, custom_responder=fail_on_email)
    summary = asyncio.run(extract_claims_for_contact("cnt_maya", provider, db_path=db_file))

    # Email failed, but both notes succeeded and preserved ownership metadata
    assert "email:eml_maya_1" in summary.failed_sources
    assert summary.sources_extracted == 2

    with db_session(db_file) as conn:
        priv_row = conn.execute(
            "SELECT owner_user_ids_json FROM extracted_claims WHERE source_id = 'ins_maya_priv';"
        ).fetchone()
        shared_row = conn.execute(
            "SELECT owner_user_ids_json FROM extracted_claims WHERE source_id = 'ins_maya_1';"
        ).fetchone()

    assert json.loads(priv_row["owner_user_ids_json"]) == ["usr_sarah"]
    assert json.loads(shared_row["owner_user_ids_json"]) == ["*"]
