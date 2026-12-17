"""Verification tests for Chunk 1: SQLite schema, LLM adapter, and FastAPI routes."""

import asyncio
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.db import db_session, init_db
from app.llm.base import LLMError
from app.llm.mock import MockLLMProvider
from app.main import app
from app.models import PingStructuredOutput


def test_sqlite_schema_creation(tmp_path: Path) -> None:
    db_file = tmp_path / "test_crm.db"
    init_db(db_file)

    expected_tables = {
        "users",
        "contacts",
        "emails",
        "email_mailboxes",
        "contact_email_links",
        "meetings",
        "meeting_transcripts",
        "contact_insights",
        "simulated_live_events",
        "extracted_claims",
        "contact_profiles",
        "profile_versions",
    }

    with db_session(db_file) as conn:
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%';"
        ).fetchall()
        found_tables = {row["name"] for row in rows}

    assert expected_tables.issubset(found_tables)


def test_mock_llm_structured_output() -> None:
    provider = MockLLMProvider()
    result = asyncio.run(
        provider.generate_structured(
            system_instruction="Extract details.",
            user_prompt="Alex Chen is VP Eng at Acme.",
            schema=PingStructuredOutput,
        )
    )
    assert isinstance(result.data, PingStructuredOutput)
    assert result.data.contact_name == "Alex Chen"
    assert result.usage.total_tokens > 0
    assert provider.call_count == 1


def test_llm_retries_on_malformed_json_then_recovers() -> None:
    attempts = {"count": 0}

    def flaky_responder(_schema, _sys, _prompt) -> str:
        attempts["count"] += 1
        if attempts["count"] == 1:
            return "{not valid json"
        return json.dumps(
            {
                "contact_name": "Priya Nair",
                "role_or_company": "CTO at Nova",
                "key_takeaway": "Focused on latency.",
            }
        )

    provider = MockLLMProvider(max_retries=1, custom_responder=flaky_responder)
    result = asyncio.run(
        provider.generate_structured(
            system_instruction="Extract details.",
            user_prompt="Priya Nair",
            schema=PingStructuredOutput,
        )
    )
    assert result.data.contact_name == "Priya Nair"
    assert provider.call_count == 2


def test_llm_raises_clean_error_after_exhausting_retries() -> None:
    provider = MockLLMProvider(
        max_retries=1,
        custom_responder=lambda _s, _sys, _p: "still broken",
    )
    with pytest.raises(LLMError):
        asyncio.run(
            provider.generate_structured(
                system_instruction="Extract details.",
                user_prompt="test",
                schema=PingStructuredOutput,
            )
        )
    assert provider.call_count == 2


def test_fastapi_health_and_mock_ping(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "database_path", str(tmp_path / "api_test.db"))
    monkeypatch.setattr(settings, "llm_provider", "mock")

    with TestClient(app) as client:
        health = client.get("/health")
        assert health.status_code == 200
        body = health.json()
        assert body["status"] == "ok"
        assert body["llm_provider"] == "mock"

        ping = client.post("/api/debug/llm-ping", json={"text": "Test note"})
        assert ping.status_code == 200
        ping_body = ping.json()
        assert ping_body["data"]["contact_name"] == "Alex Chen"
