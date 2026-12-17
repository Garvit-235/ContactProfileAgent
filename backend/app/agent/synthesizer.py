"""Stage 2 Agent: Synthesizes compact atomic claims into a grounded Contact Profile."""

import json
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from app.agent.schemas import ContactProfileData, ProfileClaimBullet
from app.db import db_session
from app.llm.base import LLMError, LLMProvider
from app.models import TokenUsage

logger = logging.getLogger(__name__)

STAGE2_SYSTEM_INSTRUCTION = """You are a senior sales intelligence analyst preparing a concise, accurate, strictly grounded Contact Profile for an account executive before a call.

You will receive ONLY atomic evidence claims extracted from emails, meeting transcripts, and teammate notes—sorted chronologically.

Follow these strict rules:
1. GROUNDING & CITATIONS:
   - Every claim in every section MUST cite one or more exact claim IDs (e.g., "clm_...") from the Evidence Ledger.
   - Never invent facts, tools, timelines, or personal details to fill empty sections.
2. ONE-OFF EVENTS VS. ENDURING TRAITS:
   - Claims marked `one_off=True` (e.g., a single delayed flight, a short conference trip) MUST NOT be turned into permanent traits or listed under `notable_personal_details`.
   - Leave `notable_personal_details` as an empty list `[]` if there are no enduring personal details supported by the claims.
3. EPISTEMIC SEPARATION & UNVERIFIED SPEAKERS:
   - Distinguish `direct_contact` (highest trust), `colleague_feedback` (explicit corrections), `colleague_note` (second-hand notes/rumors), `other_participant` (someone else in the thread/meeting), and `unverified_speaker` (e.g., "Speaker 2" or "ConfRoom-3B").
   - For claims backed only by `unverified_speaker` or uncorroborated `colleague_note`, use lower `confidence` ("low" or "medium"), explicitly state the basis in `attribution_basis`, and add a follow-up item in `open_questions_and_gaps` if verification is needed.
4. CONTRADICTIONS & EVOLVING FACTS:
   - Newer `direct_contact` statements and `colleague_feedback` corrections supersede older `colleague_note` rumors or outdated priorities.
   - Reflect the latest reality in the main profile sections and document what changed in `conflicts_and_changes`.
5. SPARSE CONTACTS:
   - If evidence is thin, keep unsupported sections empty (`[]`) and populate `open_questions_and_gaps` with the key unknowns a salesperson should ask."""


@dataclass
class SynthesisResult:
    """Result of Stage 2 synthesis and atomic version persistence."""

    contact_id: str
    version: int
    profile: ContactProfileData
    token_usage: TokenUsage
    claims_considered: int


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _format_claims_ledger(claim_rows: list[dict]) -> str:
    """Render compact claim entries for Stage 2 synthesis."""
    lines: list[str] = []
    for row in claim_rows:
        one_off = "true" if row["is_one_off_event"] else "false"
        lines.append(
            f"[{row['id']}] ({row['source_timestamp']} | {row['source_type']} | "
            f"attribution={row['attribution_confidence']} | speaker={row['speaker_label']} | "
            f"category={row['category']} | one_off={one_off})\n"
            f"Claim: {row['claim_text']}"
        )
    return "\n\n".join(lines)


def _sanitize_citations(
    profile: ContactProfileData, valid_claim_ids: set[str]
) -> ContactProfileData:
    """Remove any hallucinated claim IDs not present in the contact's Evidence Ledger."""

    def filter_ids(ids: list[str]) -> list[str]:
        seen: set[str] = set()
        cleaned: list[str] = []
        for cid in ids:
            if cid in valid_claim_ids and cid not in seen:
                seen.add(cid)
                cleaned.append(cid)
        return cleaned

    def clean_bullets(bullets: list[ProfileClaimBullet]) -> list[ProfileClaimBullet]:
        return [
            b.model_copy(update={"citation_claim_ids": filter_ids(b.citation_claim_ids)})
            for b in bullets
        ]

    return profile.model_copy(
        update={
            "overview_citation_claim_ids": filter_ids(profile.overview_citation_claim_ids),
            "role_scope_and_relationships": clean_bullets(profile.role_scope_and_relationships),
            "goals_and_priorities": clean_bullets(profile.goals_and_priorities),
            "concerns_risks_pain_points": clean_bullets(profile.concerns_risks_pain_points),
            "communication_preferences": clean_bullets(profile.communication_preferences),
            "notable_personal_details": clean_bullets(profile.notable_personal_details),
            "open_questions_and_gaps": clean_bullets(profile.open_questions_and_gaps),
            "conflicts_and_changes": [
                c.model_copy(update={"citation_claim_ids": filter_ids(c.citation_claim_ids)})
                for c in profile.conflicts_and_changes
            ],
        }
    )


async def synthesize_profile_for_contact(
    contact_id: str,
    provider: LLMProvider,
    *,
    db_path: Path | None = None,
    stage1_usage: TokenUsage | None = None,
) -> SynthesisResult:
    """Synthesize a contact's stored claims into a new atomic profile version."""
    with db_session(db_path) as conn:
        contact_row = conn.execute(
            "SELECT id, name, email, company, title FROM contacts WHERE id = ?;",
            (contact_id,),
        ).fetchone()
        if contact_row is None:
            raise ValueError(f"Contact '{contact_id}' not found.")
        contact = dict(contact_row)

        claim_rows = [
            dict(r)
            for r in conn.execute(
                """
                SELECT * FROM extracted_claims
                WHERE contact_id = ?
                ORDER BY source_timestamp ASC, id ASC;
                """,
                (contact_id,),
            ).fetchall()
        ]

        state_row = conn.execute(
            "SELECT active_version FROM contact_profiles WHERE contact_id = ?;",
            (contact_id,),
        ).fetchone()
        current_version = int(state_row["active_version"]) if state_row else 0

        conn.execute(
            """
            INSERT INTO contact_profiles (contact_id, active_version, status, last_error)
            VALUES (?, ?, 'processing', NULL)
            ON CONFLICT(contact_id) DO UPDATE SET status = 'processing';
            """,
            (contact_id, current_version),
        )

    valid_claim_ids = {r["id"] for r in claim_rows}

    if not claim_rows:
        profile = ContactProfileData(
            overview_summary=(
                f"{contact['name']} ({contact['title']} at {contact['company']}) "
                "currently has no verified interaction evidence recorded."
            ),
            open_questions_and_gaps=[
                ProfileClaimBullet(
                    statement="No emails, meeting transcripts, or teammate notes are available yet.",
                    confidence="high",
                    attribution_basis="System observation (0 claims)",
                    citation_claim_ids=[],
                )
            ],
        )
        usage = TokenUsage(model="none")
    else:
        ledger_text = _format_claims_ledger(claim_rows)
        user_prompt = (
            f"Contact Header:\n"
            f"- Name: {contact['name']}\n"
            f"- Title: {contact['title']}\n"
            f"- Company: {contact['company']}\n"
            f"- Email: {contact['email']}\n\n"
            f"Evidence Ledger ({len(claim_rows)} chronological claims):\n\n"
            f"{ledger_text}"
        )

        try:
            llm_result = await provider.generate_structured(
                system_instruction=STAGE2_SYSTEM_INSTRUCTION,
                user_prompt=user_prompt,
                schema=ContactProfileData,
            )
            profile = _sanitize_citations(llm_result.data, valid_claim_ids)
            usage = llm_result.usage
        except Exception as exc:
            # Preserve active_version (Last-Known-Good) and record non-destructive error
            with db_session(db_path) as conn:
                conn.execute(
                    """
                    UPDATE contact_profiles
                    SET status = 'error', last_error = ?
                    WHERE contact_id = ?;
                    """,
                    (str(exc), contact_id),
                )
            if isinstance(exc, LLMError):
                raise
            raise LLMError(f"Profile synthesis failed: {exc}") from exc

    next_version = current_version + 1
    now_iso = _utc_now_iso()
    combined_tokens = {
        "stage1": stage1_usage.model_dump() if stage1_usage else TokenUsage().model_dump(),
        "stage2": usage.model_dump(),
        "total_tokens": (stage1_usage.total_tokens if stage1_usage else 0) + usage.total_tokens,
    }

    with db_session(db_path) as conn:
        conn.execute(
            """
            INSERT INTO profile_versions (
                contact_id, version, profile_json, token_usage_json, created_at
            )
            VALUES (?, ?, ?, ?, ?);
            """,
            (
                contact_id,
                next_version,
                profile.model_dump_json(),
                json.dumps(combined_tokens),
                now_iso,
            ),
        )
        conn.execute(
            """
            UPDATE contact_profiles
            SET active_version = ?, status = 'idle', last_error = NULL, updated_at = ?
            WHERE contact_id = ?;
            """,
            (next_version, now_iso, contact_id),
        )

    return SynthesisResult(
        contact_id=contact_id,
        version=next_version,
        profile=profile,
        token_usage=usage,
        claims_considered=len(claim_rows),
    )
