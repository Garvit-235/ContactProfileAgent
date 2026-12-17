"""Integration tests for Chunk 6: REST API, live event replay, note CRUD, and LKG failure mode."""

import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.agent.queue import refresh_queue
from app.agent.schemas import ClaimExtractionResponse, ContactProfileData
from app.config import settings
from app.llm.mock import MockLLMProvider
from app.main import app


def _api_mock_responder(schema, _sys: str, user_prompt: str) -> str:
    if schema is ClaimExtractionResponse:
        return json.dumps(
            {
                "claims": [
                    {
                        "category": "goal_priority",
                        "claim_text": "Grounded claim from interaction.",
                        "excerpt": user_prompt.splitlines()[-2][:55],
                        "speaker_label": "Contact",
                        "attribution_confidence": "direct_contact",
                        "is_one_off_event": False,
                    }
                ]
            }
        )
    if schema is ContactProfileData:
        claim_ids = re.findall(r"\[(clm_[a-f0-9]+)\]", user_prompt)
        cid = claim_ids[0] if claim_ids else "clm_none"
        return json.dumps(
            {
                "overview_summary": "Synthesized profile summary.",
                "overview_citation_claim_ids": [cid],
                "role_scope_and_relationships": [],
                "goals_and_priorities": [
                    {
                        "statement": "Primary priority tracked in CRM.",
                        "confidence": "high",
                        "attribution_basis": "Direct from contact",
                        "citation_claim_ids": [cid],
                    }
                ],
                "concerns_risks_pain_points": [],
                "communication_preferences": [],
                "notable_personal_details": [],
                "open_questions_and_gaps": [],
                "conflicts_and_changes": [],
            }
        )
    return schema().model_dump_json()


@pytest.fixture()
def api_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr(settings, "database_path", str(tmp_path / "chunk6_api.db"))
    monkeypatch.setattr(settings, "llm_provider", "mock")
    refresh_queue.simulate_next_failure = False

    monkeypatch.setattr(
        "app.agent.queue.get_llm_provider",
        lambda: MockLLMProvider(custom_responder=_api_mock_responder),
    )

    with TestClient(app) as client:
        yield client


def test_contacts_refresh_notes_crud_and_sources(api_client: TestClient) -> None:
    users = api_client.get("/api/users").json()
    assert len(users) == 4

    contacts = api_client.get("/api/contacts").json()
    assert len(contacts) == 3

    # Refresh Maya -> version 1
    ref = api_client.post("/api/contacts/cnt_maya/refresh")
    assert ref.status_code == 200
    assert ref.json()["version"] == 1

    # Add a private note owned by usr_sarah
    created = api_client.post(
        "/api/contacts/cnt_maya/insights",
        json={
            "user_id": "usr_sarah",
            "kind": "NOTE",
            "text": "Private note: 12% pricing flexibility approved.",
            "is_private": True,
        },
    )
    assert created.status_code == 200
    ins_id = created.json()["id"]

    sarah_notes = api_client.get('/api/contacts/cnt_maya/insights?viewer_user_id=usr_sarah').json()
    marcus_notes = api_client.get('/api/contacts/cnt_maya/insights?viewer_user_id=usr_marcus').json()
    assert any(note['id'] == ins_id for note in sarah_notes)
    assert all(note['id'] != ins_id for note in marcus_notes)
    sarah_contacts = api_client.get('/api/contacts?viewer_user_id=usr_sarah').json()
    marcus_contacts = api_client.get('/api/contacts?viewer_user_id=usr_marcus').json()
    sarah_count = next(c['insight_count'] for c in sarah_contacts if c['id'] == 'cnt_maya')
    marcus_count = next(c['insight_count'] for c in marcus_contacts if c['id'] == 'cnt_maya')
    assert sarah_count == marcus_count + 1

    # Source inspection allows Sarah and redacts Marcus
    sarah_src = api_client.get(
        f"/api/sources/insight/{ins_id}?viewer_user_id=usr_sarah"
    ).json()
    marcus_src = api_client.get(
        f"/api/sources/insight/{ins_id}?viewer_user_id=usr_marcus"
    ).json()
    assert sarah_src["restricted"] is False
    assert "12% pricing flexibility" in sarah_src["content"]
    assert marcus_src["restricted"] is True
    assert "12%" not in marcus_src["content"]

    # Edit note -> version increments
    edited = api_client.patch(
        f"/api/insights/{ins_id}",
        json={"text": "Private note: 15% pricing flexibility approved."},
    )
    assert edited.status_code == 200

    # Delete note -> claims removed, version increments
    deleted = api_client.delete(f"/api/insights/{ins_id}")
    assert deleted.status_code == 200
    profile = api_client.get("/api/contacts/cnt_maya/profile").json()
    assert profile["active_version"] == 4


def test_live_event_replay_burst_and_failure_mode(api_client: TestClient) -> None:
    # Seed initial profiles
    all_ref = api_client.post("/api/contacts/refresh-all")
    assert all_ref.status_code == 200

    # Replay next single staged event (evt_1 -> cnt_elena)
    nxt = api_client.post("/api/events/next")
    assert nxt.status_code == 200
    assert nxt.json()["event"]["event_id"] == "evt_1"

    # Replay burst of 2 events (evt_2, evt_3) with debounced coalescing
    burst = api_client.post("/api/events/burst?count=2")
    assert burst.status_code == 200
    assert len(burst.json()["applied_events"]) == 2

    # Arm simulated LLM failure -> refresh fails cleanly, LKG profile stays intact
    api_client.post("/api/demo/failure-mode", json={"simulate_next_failure": True})
    failed_ref = api_client.post("/api/contacts/cnt_elena/refresh")
    assert failed_ref.status_code == 502

    profile = api_client.get("/api/contacts/cnt_elena/profile").json()
    assert profile["status"] == "error"
    assert profile["active_version"] >= 1
    assert profile["profile"] is not None
