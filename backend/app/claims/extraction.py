"""Claim + evidence extraction: one model call, validated, then VERIFIED by us.

Design, the "why":
- Same shape as paper_analysis.py: plain values in, plain result out, no ORM.
  The CLAIMS stage adapts papers to this function and stores the outcome.
- The model's reply is untrusted output (rule 3): parsed into Pydantic models,
  ONE repair attempt, then a PARTIAL fallback keeping each claim that is valid
  on its own. A claim with no usable excerpt is dropped, because a claim without
  evidence is just an opinion.
- Rule 4 is enforced HERE, not in the prompt: every excerpt the model returns is
  checked with the evidence verifier against the paper text. The model's own
  opinion of its quote is never used. Anything not matched stays UNVERIFIED and
  is stored that way; nothing is silently dropped, so the brief can show it as
  "unverified".
- The excerpt is checked against the full text when we have it, otherwise against
  the abstract (and each evidence item records which, so the brief can say so).
- Paper text travels only in `untrusted_text` (rule 2). The paper cannot make us
  do anything: this function has no tools, and the gate guards the one call.
- GateBlocked is never caught here: a block belongs to the orchestrator.
"""

import json
import re
from dataclasses import dataclass
from enum import Enum

from pydantic import BaseModel, Field, ValidationError, field_validator

from app.claims.evidence import Reason, Source, VerificationStatus, verify_excerpt
from app.llm.provider import LLMRequest, ProviderError
from app.llm.router import LLMRouter, Tier

MAX_PROMPT_CHARS = 24_000  # same budget as paper_analysis; tune from logged token use
MAX_CLAIMS = 8  # per paper
MAX_EXCERPTS = 3  # per claim
MAX_CLAIM_CHARS = 500
MAX_EXCERPT_CHARS = 600
MAX_FIELD_CHARS = 200
CLAIM_TYPES = ("RESULT", "METHOD", "COMPARISON", "LIMITATION", "OTHER")
_WS = re.compile(r"\s+")


def _tidy(value: str, limit: int) -> str:
    return _WS.sub(" ", value).strip()[:limit]


class ClaimModel(BaseModel):
    """One claim as the model must return it. Extra keys are ignored."""

    text: str = Field(min_length=1)
    type: str = "OTHER"
    excerpts: list[str] = Field(min_length=1)
    confidence: float | None = None
    dataset: str | None = None
    methodology: str | None = None
    metric: str | None = None

    @field_validator("text")
    @classmethod
    def _text(cls, value: str) -> str:
        value = _tidy(value, MAX_CLAIM_CHARS)
        if not value:
            raise ValueError("claim text is empty")
        return value

    @field_validator("type")
    @classmethod
    def _type(cls, value: str) -> str:
        value = value.strip().upper()
        return value if value in CLAIM_TYPES else "OTHER"  # unknown label: do not reject the claim

    @field_validator("excerpts")
    @classmethod
    def _excerpts(cls, value: list[str]) -> list[str]:
        cleaned = [e for e in (_tidy(v, MAX_EXCERPT_CHARS) for v in value) if e][:MAX_EXCERPTS]
        if not cleaned:
            raise ValueError("no usable excerpt")
        return cleaned

    @field_validator("confidence")
    @classmethod
    def _confidence(cls, value: float | None) -> float | None:
        return None if value is None else min(1.0, max(0.0, value))

    @field_validator("dataset", "methodology", "metric")
    @classmethod
    def _opt(cls, value: str | None) -> str | None:
        return (_tidy(value, MAX_FIELD_CHARS) or None) if value else None


class ClaimsReply(BaseModel):
    claims: list[ClaimModel] = Field(default_factory=list)


class ExtractionStatus(str, Enum):
    OK = "OK"
    PARTIAL = "PARTIAL"  # some claims were dropped as invalid
    FAILED = "FAILED"  # nothing usable; leave the paper for a later run


@dataclass(frozen=True)
class EvidenceItem:
    excerpt: str
    status: VerificationStatus
    reason: Reason
    source: Source


@dataclass(frozen=True)
class ExtractedClaim:
    claim: ClaimModel
    evidence: list[EvidenceItem]

    @property
    def supported(self) -> bool:
        """True only if at least one excerpt was found in the paper text."""
        return any(e.status is VerificationStatus.VERIFIED for e in self.evidence)


@dataclass(frozen=True)
class ExtractionResult:
    status: ExtractionStatus
    claims: list[ExtractedClaim]
    source: Source
    text_truncated: bool
    model_version: str | None
    note: str  # short, free of paper text


def _instructions(research_question: str, source: Source) -> str:
    scope = ("Only the title and abstract are available." if source is Source.ABSTRACT
             else "The full paper text is provided (it may be cut short).")
    return (
        "You extract the main claims of one research paper for a literature-monitoring "
        "mission.\n"
        f"Mission question: {research_question}\n{scope}\n"
        f"Return at most {MAX_CLAIMS} claims the paper itself makes. Every claim needs "
        "one or more excerpts copied WORD FOR WORD from the paper text. Never paraphrase "
        "an excerpt and never invent one. If nothing can be quoted, return no claims.\n"
        "Reply with ONLY a JSON object:\n"
        '{"claims": [{"text": "<the claim>", '
        f'"type": "<one of {", ".join(CLAIM_TYPES)}>", '
        '"excerpts": ["<verbatim quote>"], "confidence": <0..1>, '
        '"dataset": "<or null>", "methodology": "<or null>", "metric": "<or null>"}]}'
    )


def _paper_block(title: str, abstract: str | None, full_text: str | None) -> tuple[str, bool]:
    body = full_text.strip() if full_text and full_text.strip() else (abstract or "").strip()
    body = body or "(no text available)"
    return f"Title: {title}\nText: {body[:MAX_PROMPT_CHARS]}", len(body) > MAX_PROMPT_CHARS


def _error_hint(exc: Exception) -> str:
    """Field names and error types only: `input` values may echo untrusted text."""
    if isinstance(exc, ValidationError):
        parts = [f"{'.'.join(str(p) for p in e['loc']) or 'reply'}: {e['type']}"
                 for e in exc.errors()]
        return "; ".join(parts) or "invalid"
    return "not valid JSON"


def _parse(text: str) -> list[ClaimModel]:
    return ClaimsReply.model_validate(json.loads(text)).claims[:MAX_CLAIMS]


def _salvage(text: str) -> list[ClaimModel]:
    """Keep each claim that validates on its own. Empty list means nothing usable."""
    try:
        raw = json.loads(text)
    except ValueError:
        return []
    items = raw.get("claims") if isinstance(raw, dict) else None
    if not isinstance(items, list):
        return []
    kept: list[ClaimModel] = []
    for item in items:
        try:
            kept.append(ClaimModel.model_validate(item))
        except ValidationError:
            continue
    return kept[:MAX_CLAIMS]


def _verify(claims: list[ClaimModel], paper_text: str | None, source: Source) -> list[ExtractedClaim]:
    """Rule 4. Our string match decides; the model's confidence never does."""
    out = []
    for claim in claims:
        items = []
        for excerpt in claim.excerpts:
            v = verify_excerpt(excerpt, paper_text, source=source)
            items.append(EvidenceItem(excerpt, v.status, v.reason, v.source))
        out.append(ExtractedClaim(claim, items))
    return out


def extract_claims(
    router: LLMRouter,
    run_id: int,
    *,
    research_question: str,
    title: str,
    abstract: str | None,
    full_text: str | None,
) -> ExtractionResult:
    has_full = bool(full_text and full_text.strip())
    source = Source.FULL_TEXT if has_full else Source.ABSTRACT
    check_text = full_text if has_full else abstract
    block, truncated = _paper_block(title, abstract, full_text)
    request = LLMRequest(
        instructions=_instructions(research_question, source),
        untrusted_text=block,
        json_mode=True,
        max_output_tokens=1500,
        timeout_s=120.0,
    )
    version: str | None = None

    def result(status: ExtractionStatus, claims: list[ClaimModel], note: str) -> ExtractionResult:
        return ExtractionResult(status, _verify(claims, check_text, source), source,
                                truncated, version, note)

    try:
        response = router.generate(run_id, request, purpose="claims", tier=Tier.HARD)
        version = f"{response.provider}:{response.model}"
        try:
            return result(ExtractionStatus.OK, _parse(response.text), "")
        except (ValueError, ValidationError) as exc:
            bad, hint = response.text, _error_hint(exc)
        repair = LLMRequest(
            instructions=(request.instructions + f"\n\nYour previous reply was invalid ({hint}). "
                          "Reply again with ONLY the JSON object described above."),
            untrusted_text=block + "\n\nPrevious invalid reply:\n" + bad,  # may echo paper text
            json_mode=True,
            max_output_tokens=request.max_output_tokens,
            timeout_s=request.timeout_s,
        )
        response = router.generate(run_id, repair, purpose="claims_repair", tier=Tier.HARD)
        version = f"{response.provider}:{response.model}"
        try:
            return result(ExtractionStatus.OK, _parse(response.text), "")
        except (ValueError, ValidationError):
            salvaged = _salvage(response.text)
    except ProviderError as exc:
        return result(ExtractionStatus.FAILED, [], f"model unavailable ({type(exc).__name__})")
    if not salvaged:
        return result(ExtractionStatus.FAILED, [], "model reply stayed invalid after one repair")
    return result(ExtractionStatus.PARTIAL, salvaged, "some claims were invalid and were dropped")
