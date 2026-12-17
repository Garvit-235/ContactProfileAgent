"""Structured Pydantic schemas for Stage 1 claims and Stage 2 synthesized profiles."""

from typing import Literal
from pydantic import BaseModel, Field


ClaimCategory = Literal[
    "role_scope",
    "relationship",
    "goal_priority",
    "concern_risk",
    "communication_style",
    "personal_detail",
    "open_question",
]

AttributionConfidence = Literal[
    "direct_contact",
    "colleague_feedback",
    "colleague_note",
    "other_participant",
    "unverified_speaker",
]


class ExtractedClaimItem(BaseModel):
    """Single atomic claim extracted from one cleaned source item."""

    category: ClaimCategory = Field(
        description="Which profile dimension this claim informs."
    )
    claim_text: str = Field(
        description="Concise, standalone factual statement grounded in the source."
    )
    excerpt: str = Field(
        description="Short verbatim quote from the source text supporting this claim."
    )
    speaker_label: str = Field(
        description="Name or label of the person who wrote, said, or noted this."
    )
    attribution_confidence: AttributionConfidence = Field(
        description=(
            "Epistemic status: direct_contact (verified contact email/named speaker), "
            "colleague_feedback (FEEDBACK correction), colleague_note (NOTE), "
            "other_participant (another named attendee/sender), or "
            "unverified_speaker (generic/unverified transcript label like Speaker 2 or ConfRoom-3B)."
        )
    )
    is_one_off_event: bool = Field(
        default=False,
        description=(
            "True if this describes a single transient event (e.g., one flight delay, "
            "attending a conference next week, OOO) rather than an enduring trait or preference."
        ),
    )


class ClaimExtractionResponse(BaseModel):
    """Stage 1 LLM structured output for a single source item."""

    claims: list[ExtractedClaimItem] = Field(
        default_factory=list,
        description="Zero or more atomic claims supported by this source.",
    )


class ProfileClaimBullet(BaseModel):
    """A grounded statement inside a synthesized contact profile section."""

    statement: str = Field(
        description="Clear, concise bullet point for a salesperson preparing for a call."
    )
    confidence: Literal["high", "medium", "low"] = Field(
        description="Confidence based on source directness and corroboration."
    )
    attribution_basis: str = Field(
        description=(
            "Brief note on epistemic basis, e.g. 'Direct from contact (email)', "
            "'Colleague feedback correction', or 'Unverified speaker label (ConfRoom-3B)'."
        )
    )
    citation_claim_ids: list[str] = Field(
        default_factory=list,
        description="Exact claim IDs from the provided Evidence Ledger that support this bullet.",
    )


class ContradictionResolution(BaseModel):
    """Documents how conflicting or outdated evidence was resolved."""

    topic: str = Field(description="Topic where facts evolved or conflicted.")
    resolution: str = Field(
        description="How the conflict was resolved (e.g., newer evidence or FEEDBACK superseded older note)."
    )
    citation_claim_ids: list[str] = Field(default_factory=list)


class ContactProfileData(BaseModel):
    """Stage 2 LLM structured output matching all required profile sections."""

    overview_summary: str = Field(
        description="2-4 sentence executive prep summary grounded strictly in verified evidence."
    )
    overview_citation_claim_ids: list[str] = Field(
        default_factory=list,
        description="Claim IDs supporting the overview summary.",
    )
    role_scope_and_relationships: list[ProfileClaimBullet] = Field(
        default_factory=list,
        description="Role, team scope, reporting lines, and key buying/technical stakeholders.",
    )
    goals_and_priorities: list[ProfileClaimBullet] = Field(
        default_factory=list,
        description="Current goals, initiatives, and business/technical priorities.",
    )
    concerns_risks_pain_points: list[ProfileClaimBullet] = Field(
        default_factory=list,
        description="Blockers, risks, objections, and operational pain points.",
    )
    communication_preferences: list[ProfileClaimBullet] = Field(
        default_factory=list,
        description="Preferred channels, cadence, format, and working style.",
    )
    notable_personal_details: list[ProfileClaimBullet] = Field(
        default_factory=list,
        description=(
            "Only enduring personal details explicitly supported by data (e.g., marathon training). "
            "Leave EMPTY if nothing is supported; never include one-off travel/logistics."
        ),
    )
    open_questions_and_gaps: list[ProfileClaimBullet] = Field(
        default_factory=list,
        description="Important unknowns, missing stakeholder/budget info, or unverified claims needing confirmation.",
    )
    conflicts_and_changes: list[ContradictionResolution] = Field(
        default_factory=list,
        description="Timeline shifts, superseded notes, or resolved contradictions.",
    )
