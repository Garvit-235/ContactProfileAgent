"""Verification tests for Chunk 5: Stage 2 synthesis, citation sanitization, and LKG safety."""

import asyncio
import json
import re
from pathlib import Path

import pytest

from app.agent.pipeline import get_contact_profile_view, refresh_contact_profile
from app.agent.schemas import ClaimExtractionResponse, ContactProfileData
from app.db import db_session
from app.ingestion.loader import load_dataset_into_db
from app.llm.base import LLMError
from app.llm.mock import MockLLMProvider
from data.generate_dataset import build_synthetic_dataset


def _two_stage_mock_responder(schema, _sys: str, user_prompt: str) -> str:
    if schema is ClaimExtractionResponse:
        is_private = "Private AE note" in user_prompt
        return json.dumps(
            {
                "claims": [
                    {
                        "category": "goal_priority",
                        "claim_text": "Needs sandbox and AWS/Snowflake integration.",
                        "excerpt": user_prompt.splitlines()[-2][:50],
                        "speaker_label": "Maya Lin",
                        "attribution_confidence": "colleague_note"
                        if is_private
                        else "direct_contact",
                        "is_one_off_event": False,
                    }
                ]
            }
        )

    if schema is ContactProfileData:
        claim_ids = re.findall(r"\[(clm_[a-f0-9]+)\]", user_prompt)
        first_id = claim_ids[0] if claim_ids else "clm_missing"
        # Intentionally include one bogus claim ID ("clm_hallucinated") to test sanitization
        return json.dumps(
            {
                "overview_summary": "Maya Lin leads Operations at Orbit Robotics and requested a telemetry sandbox.",
                "overview_citation_claim_ids": [first_id, "clm_hallucinated"],
                "role_scope_and_relationships": [
                    {
                        "statement": "Director of Operations overseeing ops engineering.",
                        "confidence": "high",
                        "attribution_basis": "Direct from contact (email)",
                        "citation_claim_ids": [first_id],
                    }
                ],
                "goals_and_priorities": [
                    {
                        "statement": "Evaluate telemetry ingestion in a trial sandbox.",
                        "confidence": "high",
                        "attribution_basis": "Direct from contact (email)",
                        "citation_claim_ids": [first_id, "clm_hallucinated"],
                    }
                ],
                "concerns_risks_pain_points": [],
                "communication_preferences": [],
                "notable_personal_details": [],
                "open_questions_and_gaps": [
                    {
                        "statement": "Budget owner and Q1 procurement timeline are not yet confirmed.",
                        "confidence": "high",
                        "attribution_basis": "Teammate note",
                        "citation_claim_ids": [first_id],
                    }
                ],
                "conflicts_and_changes": [],
            }
        )

    return schema().model_dump_json()


def test_end_to_end_refresh_and_citation_sanitization(tmp_path: Path) -> None:
    db_file = tmp_path / "synth_test.db"
    load_dataset_into_db(build_synthetic_dataset(), db_path=db_file, reset=True)

    provider = MockLLMProvider(custom_responder=_two_stage_mock_responder)
    result = asyncio.run(refresh_contact_profile("cnt_maya", provider, db_path=db_file))

    assert result.synthesis.version == 1
    assert result.synthesis.claims_considered == 2

    # Bogus "clm_hallucinated" must be stripped while real claim IDs remain
    view = get_contact_profile_view("cnt_maya", db_path=db_file)
    assert view["active_version"] == 1
    assert view["status"] == "idle"
    profile = view["profile"]
    assert "clm_hallucinated" not in profile["overview_citation_claim_ids"]
    assert len(profile["overview_citation_claim_ids"]) == 1
    cited_id = profile["overview_citation_claim_ids"][0]
    assert cited_id in view["citations"]
    assert profile["notable_personal_details"] == []


def test_last_known_good_profile_preserved_on_stage2_failure(tmp_path: Path) -> None:
    db_file = tmp_path / "lkg_test.db"
    load_dataset_into_db(build_synthetic_dataset(), db_path=db_file, reset=True)

    ok_provider = MockLLMProvider(custom_responder=_two_stage_mock_responder)
    asyncio.run(refresh_contact_profile("cnt_maya", ok_provider, db_path=db_file))

    # Now simulate Stage 2 returning broken JSON after a new note arrives
    with db_session(db_file) as conn:
        conn.execute(
            """
            INSERT INTO contact_insights (
                id, contact_id, user_id, author_name, kind, text, is_private, created_at, updated_at
            )
            VALUES (
                'ins_maya_new', 'cnt_maya', 'usr_sarah', 'Sarah Jenkins',
                'NOTE', 'Follow-up call scheduled.', 0,
                '2026-12-16T10:00:00Z', '2026-12-16T10:00:00Z'
            );
            """
        )

    def broken_stage2_responder(schema, sys_inst: str, prompt: str) -> str:
        if schema is ContactProfileData:
            return "{malformed json output"
        return _two_stage_mock_responder(schema, sys_inst, prompt)

    failing_provider = MockLLMProvider(max_retries=0, custom_responder=broken_stage2_responder)
    with pytest.raises(LLMError):
        asyncio.run(refresh_contact_profile("cnt_maya", failing_provider, db_path=db_file))

    # Active version MUST stay 1 and profile MUST still load cleanly despite error status
    view = get_contact_profile_view("cnt_maya", db_path=db_file)
    assert view["active_version"] == 1
    assert view["status"] == "error"
    assert view["last_error"] is not None
    assert view["profile"] is not None
    assert "Orbit Robotics" in view["profile"]["overview_summary"]


def test_citation_redaction_for_private_sources(tmp_path: Path) -> None:
    db_file = tmp_path / "privacy_test.db"
    load_dataset_into_db(build_synthetic_dataset(), db_path=db_file, reset=True)

    # Add a private note owned strictly by usr_sarah
    with db_session(db_file) as conn:
        conn.execute(
            """
            INSERT INTO contact_insights (
                id, contact_id, user_id, author_name, kind, text, is_private, created_at, updated_at
            )
            VALUES (
                'ins_maya_priv', 'cnt_maya', 'usr_sarah', 'Sarah Jenkins',
                'NOTE', 'Private AE note: secret discount floor is 20%.', 1,
                '2026-12-11T10:00:00Z', '2026-12-11T10:00:00Z'
            );
            """
        )

    provider = MockLLMProvider(custom_responder=_two_stage_mock_responder)
    asyncio.run(refresh_contact_profile("cnt_maya", provider, db_path=db_file))

    sarah_view = get_contact_profile_view("cnt_maya", viewer_user_id="usr_sarah", db_path=db_file)
    marcus_view = get_contact_profile_view("cnt_maya", viewer_user_id="usr_marcus", db_path=db_file)

    sarah_priv = [c for c in sarah_view["citations"].values() if c["source_id"] == "ins_maya_priv"][0]
    marcus_priv = [c for c in marcus_view["citations"].values() if c["source_id"] == "ins_maya_priv"][0]

    assert sarah_priv["restricted"] is False
    assert "Private AE note" in sarah_priv["excerpt"]

    assert marcus_priv["restricted"] is True
    assert "Restricted source" in marcus_priv["excerpt"]
    assert "20%" not in marcus_priv["excerpt"]
