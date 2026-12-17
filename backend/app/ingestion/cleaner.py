"""Deterministic Stage 0 ingestion hygiene: noise filtering, email cleaning, and transcript chunking.

All functions in this module run locally with zero LLM token cost.
"""

import hashlib
import re
from dataclasses import dataclass
from typing import Iterable, Mapping


_EXTERNAL_BANNER_RE = re.compile(
    r"^\s*\[EXTERNAL\][^\n]*\n*",
    flags=re.IGNORECASE | re.MULTILINE,
)

# Gmail/Apple Mail reply separator: "On Mon, Sep 14, 2026 at 8:15 AM ... wrote:"
# or "On Nov 24, 2026 Elena Rostova wrote:"
_GMAIL_REPLY_HEADER_RE = re.compile(
    r"\n+\s*On\s+[A-Z][a-z]{2,8}.*?wrote:\s*\n.*$",
    flags=re.DOTALL,
)

# Outlook reply separator: "-----Original Message-----"
_OUTLOOK_REPLY_RE = re.compile(
    r"\n+\s*-{2,}\s*Original Message\s*-{2,}.*$",
    flags=re.IGNORECASE | re.DOTALL,
)

# Corporate confidentiality disclaimers
_CONFIDENTIALITY_RE = re.compile(
    r"(?:\n+\s*--\s*\n+|\n+\s*)CONFIDENTIALITY(?:\s+NOTICE)?:.*?(?=\n+\s*On\s+|\n+\s*-{2,}\s*Original|\Z)",
    flags=re.IGNORECASE | re.DOTALL,
)

# Mobile signatures & calendar boilerplate
_MOBILE_SIG_RE = re.compile(
    r"\n+\s*Sent from my (?:iPhone|iPad|Android|Galaxy|mobile device)[^\n]*",
    flags=re.IGNORECASE,
)

_CALENDAR_SIG_RE = re.compile(
    r"\n+\s*Best,\s*\n[^\n]*\nBook time on my calendar:[^\n]*",
    flags=re.IGNORECASE,
)

_NOISE_SUBJECT_PATTERNS = (
    re.compile(r"^\s*(?:automatic reply|out of office(?:\s+autoreply)?)\s*:", re.IGNORECASE),
    re.compile(r"^\s*(?:accepted|declined|tentative|canceled)\s*:", re.IGNORECASE),
)

_NOISE_BODY_PATTERNS = (
    re.compile(r"BEGIN:VCALENDAR", re.IGNORECASE),
    re.compile(r"\b(?:i am|i will be)\s+out of office\b", re.IGNORECASE),
    re.compile(r"\bhas accepted this invitation\b", re.IGNORECASE),
)

_NOISE_SENDER_PREFIXES = ("noreply@", "no-reply@", "calendar-notification@", "digest@")


@dataclass(frozen=True)
class TranscriptChunk:
    """A compact, timestamped block of consecutive meeting utterances."""

    chunk_id: str
    meeting_id: str
    chunk_index: int
    start_time: str
    end_time: str
    formatted_text: str
    content_hash: str


def compute_content_hash(text: str) -> str:
    """Return a deterministic SHA-256 hex digest for cache/dedup checks."""
    normalized = " ".join(text.split())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def is_noise_email(subject: str, from_email: str, body_text: str) -> tuple[bool, str]:
    """Identify automated calendar replies, OOO notices, and system alerts without LLM calls."""
    sender = (from_email or "").strip().lower()
    if any(sender.startswith(prefix) for prefix in _NOISE_SENDER_PREFIXES):
        return True, f"automated_sender:{sender}"

    subj = subject or ""
    for pattern in _NOISE_SUBJECT_PATTERNS:
        if pattern.search(subj):
            return True, f"noise_subject:{subj[:60]}"

    body = body_text or ""
    for pattern in _NOISE_BODY_PATTERNS:
        if pattern.search(body):
            return True, f"noise_body:{pattern.pattern}"

    return False, ""


def clean_email_body(body_text: str) -> str:
    """Strip external warnings, quoted reply chains, footers, and mobile signatures."""
    if not body_text:
        return ""

    text = body_text.replace("\r\n", "\n").replace("\r", "\n")

    # 1. Cut quoted reply chains first so nested footers disappear with them
    text = _GMAIL_REPLY_HEADER_RE.sub("", text)
    text = _OUTLOOK_REPLY_RE.sub("", text)

    # 2. Remove remaining leading '>' quoted lines
    kept_lines = [line for line in text.split("\n") if not line.lstrip().startswith(">")]
    text = "\n".join(kept_lines)

    # 3. Strip [EXTERNAL] banners, confidentiality blocks, mobile & calendar signatures
    text = _EXTERNAL_BANNER_RE.sub("", text)
    text = _CONFIDENTIALITY_RE.sub("", text)
    text = _MOBILE_SIG_RE.sub("", text)
    text = _CALENDAR_SIG_RE.sub("", text)

    # 4. Collapse 3+ newlines into double newlines and trim whitespace
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text


def chunk_meeting_transcript(
    *,
    meeting_id: str,
    title: str,
    started_at: str,
    attendees: Iterable[str],
    utterances: Iterable[Mapping[str, object]],
    max_chars: int = 2500,
) -> list[TranscriptChunk]:
    """Group timestamped utterances into bounded blocks with speaker verification hints."""
    ordered = sorted(utterances, key=lambda u: int(u["ordinal"]))
    if not ordered:
        return []

    attendees_str = ", ".join(attendees) if attendees else "Unknown"
    header = f"Meeting: {title} ({started_at})\nAttendees: {attendees_str}\n"

    chunks: list[TranscriptChunk] = []
    current_lines: list[str] = []
    current_len = len(header)
    chunk_start = str(ordered[0]["start_time"])
    chunk_end = str(ordered[0]["end_time"])

    def flush_chunk(idx: int) -> None:
        if not current_lines:
            return
        body = header + "\n".join(current_lines)
        chunks.append(
            TranscriptChunk(
                chunk_id=f"{meeting_id}__chunk_{idx}",
                meeting_id=meeting_id,
                chunk_index=idx,
                start_time=chunk_start,
                end_time=chunk_end,
                formatted_text=body,
                content_hash=compute_content_hash(body),
            )
        )

    for utt in ordered:
        speaker_name = str(utt["speaker_name"])
        speaker_uid = utt.get("speaker_user_id")
        trust_tag = "verified_teammate" if speaker_uid else "unverified_label"
        line = f"[{utt['start_time']} - {utt['end_time']}] {speaker_name} ({trust_tag}): {utt['text']}"

        if current_lines and (current_len + len(line) + 1) > max_chars:
            flush_chunk(len(chunks))
            current_lines = [line]
            current_len = len(header) + len(line)
            chunk_start = str(utt["start_time"])
            chunk_end = str(utt["end_time"])
        else:
            current_lines.append(line)
            current_len += len(line) + 1
            chunk_end = str(utt["end_time"])

    flush_chunk(len(chunks))
    return chunks
