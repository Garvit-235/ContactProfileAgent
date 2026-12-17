"""Stage 1 Agent: Incremental, hash-cached per-source claim extraction."""

import json
import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from app.agent.schemas import ClaimExtractionResponse
from app.db import db_session
from app.ingestion.hygiene import CleanedSourceItem, prepare_contact_sources
from app.llm.base import LLMError, LLMProvider
from app.models import TokenUsage

logger = logging.getLogger(__name__)

STAGE1_SYSTEM_INSTRUCTION = """You are a precise CRM evidence extraction engine.
Your job is to extract atomic, factual claims from ONE interaction source (an email, a meeting transcript chunk, or a teammate note/feedback) about a target contact.

Strict rules:
1. Extract ONLY facts explicitly stated in the provided text. Never invent or extrapolate.
2. Provide a short verbatim `excerpt` copied directly from the source text for every claim.
3. Set `attribution_confidence` carefully:
   - "direct_contact": The target contact sent the email or is clearly named on a matching line (not a generic label).
   - "colleague_feedback": A teammate's explicit FEEDBACK correction.
   - "colleague_note": A teammate's NOTE (observations, rumors, or second-hand info).
   - "other_participant": Another named colleague or client stakeholder wrote/said it (e.g., CISO in an email where contact is CC'd).
   - "unverified_speaker": A transcript utterance tagged (unverified_label) with a generic or ambiguous label like "Speaker 2" or "ConfRoom-3B". Do NOT assume an unverified label is the target contact.
4. Set `is_one_off_event=true` for single transient logistics (e.g., a one-time flight delay, out-of-office dates, attending one conference next week) so downstream synthesis does not turn them into permanent traits.
5. Keep `claim_text` concise (1 sentence), preserving dates/numbers/tools when mentioned."""


@dataclass
class ExtractionSummary:
    """Result metrics from Stage 1 incremental extraction for one contact."""

    contact_id: str
    sources_total: int = 0
    cache_hits: int = 0
    sources_extracted: int = 0
    sources_deleted: int = 0
    claims_inserted: int = 0
    failed_sources: dict[str, str] = field(default_factory=dict)
    token_usage: TokenUsage = field(default_factory=TokenUsage)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _resolve_owner_ids(item: CleanedSourceItem) -> list[str]:
    """Determine which internal user IDs can inspect this source."""
    if item.source_type == "insight" and not item.is_private:
        return ["*"]
    return list(item.owner_user_ids)


def _build_extraction_prompt(
    *,
    contact: dict[str, str],
    teammates_summary: str,
    item: CleanedSourceItem,
) -> str:
    return (
        f"Target Contact:\n"
        f"- Name: {contact['name']}\n"
        f"- Title: {contact['title']} at {contact['company']}\n"
        f"- Email: {contact['email']}\n\n"
        f"Internal Teammates (our company):\n{teammates_summary}\n\n"
        f"Source Metadata:\n"
        f"- Type: {item.source_type}\n"
        f"- Source ID: {item.source_id}\n"
        f"- Timestamp: {item.source_timestamp}\n\n"
        f"Source Content:\n"
        f"---\n{item.cleaned_text}\n---"
    )


async def extract_claims_for_contact(
    contact_id: str,
    provider: LLMProvider,
    *,
    db_path: Path | None = None,
) -> ExtractionSummary:
    """Sync extracted_claims for a contact incrementally using Stage 0 hygiene + hash caching."""
    report = prepare_contact_sources(contact_id, db_path=db_path)
    summary = ExtractionSummary(
        contact_id=contact_id,
        sources_total=len(report.items),
    )

    with db_session(db_path) as conn:
        contact_row = conn.execute(
            "SELECT id, name, email, company, title FROM contacts WHERE id = ?;",
            (contact_id,),
        ).fetchone()
        if contact_row is None:
            raise ValueError(f"Contact '{contact_id}' not found.")
        contact = dict(contact_row)

        user_rows = conn.execute("SELECT name, email, role FROM users ORDER BY name;").fetchall()
        teammates_summary = "\n".join(
            f"- {u['name']} ({u['role']}, {u['email']})" for u in user_rows
        )

        # Load existing claim hashes keyed by (source_type, source_id)
        existing_rows = conn.execute(
            """
            SELECT DISTINCT source_type, source_id, content_hash
            FROM extracted_claims
            WHERE contact_id = ?;
            """,
            (contact_id,),
        ).fetchall()
        existing_hashes: dict[tuple[str, str], set[str]] = {}
        for r in existing_rows:
            key = (r["source_type"], r["source_id"])
            existing_hashes.setdefault(key, set()).add(r["content_hash"])

        active_keys = {(item.source_type, item.source_id) for item in report.items}

        # 1. Remove claims for deleted notes or newly filtered noise (0 LLM tokens)
        stale_keys = [k for k in existing_hashes if k not in active_keys]
        for source_type, source_id in stale_keys:
            conn.execute(
                """
                DELETE FROM extracted_claims
                WHERE contact_id = ? AND source_type = ? AND source_id = ?;
                """,
                (contact_id, source_type, source_id),
            )
            summary.sources_deleted += 1

    # 2. Extract only new or modified sources (outside open write transaction during network calls)
    items_to_extract: list[CleanedSourceItem] = []
    for item in report.items:
        key = (item.source_type, item.source_id)
        hashes = existing_hashes.get(key, set())
        if hashes == {item.content_hash}:
            summary.cache_hits += 1
        else:
            items_to_extract.append(item)

    consecutive_timeouts = 0
    for item in items_to_extract:
        prompt = _build_extraction_prompt(
            contact=contact,
            teammates_summary=teammates_summary,
            item=item,
        )
        try:
            llm_result = await provider.generate_structured(
                system_instruction=STAGE1_SYSTEM_INSTRUCTION,
                user_prompt=prompt,
                schema=ClaimExtractionResponse,
            )
        except LLMError as exc:
            logger.error(
                "Stage 1 extraction failed for %s (%s/%s): %s",
                contact_id,
                item.source_type,
                item.source_id,
                exc,
            )
            summary.failed_sources[f"{item.source_type}:{item.source_id}"] = str(exc)
            if "timed out" in str(exc).lower():
                consecutive_timeouts += 1
                if consecutive_timeouts >= 2:
                    raise LLMError(
                        "Gemini timed out for two sources in a row. The saved profile is unchanged. "
                        "Check model availability or try again later."
                    ) from exc
            else:
                consecutive_timeouts = 0
            continue

        consecutive_timeouts = 0
        summary.sources_extracted += 1
        summary.token_usage.input_tokens += llm_result.usage.input_tokens
        summary.token_usage.output_tokens += llm_result.usage.output_tokens
        summary.token_usage.total_tokens += llm_result.usage.total_tokens
        summary.token_usage.model = llm_result.usage.model

        owner_ids_json = json.dumps(_resolve_owner_ids(item))
        now_iso = _utc_now_iso()

        with db_session(db_path) as conn:
            # Replace any prior version of this source's claims atomically
            conn.execute(
                """
                DELETE FROM extracted_claims
                WHERE contact_id = ? AND source_type = ? AND source_id = ?;
                """,
                (contact_id, item.source_type, item.source_id),
            )
            for claim in llm_result.data.claims:
                claim_id = f"clm_{uuid.uuid4().hex[:10]}"
                conn.execute(
                    """
                    INSERT INTO extracted_claims (
                        id, contact_id, source_type, source_id, content_hash,
                        category, claim_text, excerpt, speaker_label,
                        attribution_confidence, is_one_off_event, source_timestamp,
                        owner_user_ids_json, created_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                    """,
                    (
                        claim_id,
                        contact_id,
                        item.source_type,
                        item.source_id,
                        item.content_hash,
                        claim.category,
                        claim.claim_text,
                        claim.excerpt,
                        claim.speaker_label,
                        claim.attribution_confidence,
                        1 if claim.is_one_off_event else 0,
                        item.source_timestamp,
                        owner_ids_json,
                        now_iso,
                    ),
                )
                summary.claims_inserted += 1

    return summary
