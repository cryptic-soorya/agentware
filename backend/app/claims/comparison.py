"""Claim comparison: shortlist similar claims, then classify each pair CONSERVATIVELY.

Design, the "why":
- Two steps. Step 1 (`find_candidates`) is plain code: word overlap between claim
  texts, plus a small bonus when the datasets match. It exists so the model is
  asked about a handful of promising pairs, not every pair (rule 6: bounded).
- Step 2 (`classify_pair`) is one model call per pair. Its reply is untrusted
  output (rule 3): parsed into a Pydantic model, ONE repair attempt, then the pair
  is reported FAILED and the stage skips it. One bad pair never ends a run.
- Rule 5 lives HERE in code, not in the prompt. `_conservative` downgrades a
  CONTRADICTS to RELATED when the claims are not clearly about the same dataset
  and metric, when the model is unsure, or when either side has no VERIFIED
  excerpt (rule 4: we do not call two claims contradictory on unchecked quotes).
  Every stored relation stays POTENTIAL with its confidence.
- Claim text and excerpts come from papers, so they travel only in
  `untrusted_text` (rule 2). This module has no tools; the gate guards the call.
- GateBlocked is never caught here: a block belongs to the orchestrator.
"""

import json
import re
from dataclasses import dataclass
from enum import Enum

from pydantic import BaseModel, Field, ValidationError, field_validator

from app.llm.provider import LLMRequest, ProviderError
from app.llm.router import LLMRouter, Tier

RELATION_TYPES = ("SUPPORTS", "CONTRADICTS", "EXTENDS", "RELATED")
MIN_SIMILARITY = 0.2  # word-overlap score a pair needs to be worth a model call
DATASET_BONUS = 0.15
CANDIDATES_PER_CLAIM = 3
MIN_KEEP_CONFIDENCE = 0.3  # below this a stated relation is noise, not a finding
MIN_CONTRADICTION_CONFIDENCE = 0.6
MAX_EXPLANATION_CHARS = 500
MAX_EXCERPTS_SHOWN = 2

_WORD = re.compile(r"[a-z0-9]{3,}")
_WS = re.compile(r"\s+")
# Words that appear in nearly every claim and would make unrelated claims look alike.
_STOP = frozenset(
    "the and for with that this from are was were has have had its our their than then "
    "which when where while using used use can may not but also into over under more most "
    "paper method methods approach results result show shows shown propose proposed".split()
)


@dataclass(frozen=True)
class ClaimView:
    """A claim as the comparison sees it: plain values, no ORM."""

    claim_id: int
    paper_id: int
    text: str
    dataset: str | None = None
    methodology: str | None = None
    metric: str | None = None
    verified_excerpts: tuple[str, ...] = ()  # only excerpts our verifier matched


@dataclass(frozen=True)
class Candidate:
    new: ClaimView
    library: ClaimView
    score: float


def _words(text: str) -> frozenset[str]:
    return frozenset(w for w in _WORD.findall(text.lower()) if w not in _STOP)


def _norm(value: str | None) -> str | None:
    return _WS.sub(" ", value).strip().lower() if value and value.strip() else None


def similarity(a: ClaimView, b: ClaimView) -> float:
    """Jaccard overlap of content words, plus a bonus for the same dataset."""
    wa, wb = _words(a.text), _words(b.text)
    if not wa or not wb:
        return 0.0
    score = len(wa & wb) / len(wa | wb)
    da, db = _norm(a.dataset), _norm(b.dataset)
    if da and da == db:
        score += DATASET_BONUS
    return score


def find_candidates(
    new_claims: list[ClaimView], library: list[ClaimView], *, max_pairs: int
) -> list[Candidate]:
    """Best library matches per new claim, strongest pairs first, capped overall.

    Claims from the same paper are never compared with each other: a paper does
    not "support" itself."""
    found: list[Candidate] = []
    for new in new_claims:
        scored = [Candidate(new, lib, similarity(new, lib))
                  for lib in library if lib.paper_id != new.paper_id]
        keep = [c for c in scored if c.score >= MIN_SIMILARITY]
        keep.sort(key=lambda c: (-c.score, c.library.claim_id))
        found.extend(keep[:CANDIDATES_PER_CLAIM])
    found.sort(key=lambda c: (-c.score, c.new.claim_id, c.library.claim_id))
    return found[:max_pairs]


class VerdictModel(BaseModel):
    """The model's reply for one pair. Extra keys are ignored."""

    relation: str
    confidence: float | None = None
    explanation: str = ""
    comparable: bool = False  # same dataset, metric and conditions?

    @field_validator("relation")
    @classmethod
    def _relation(cls, value: str) -> str:
        value = value.strip().upper()
        if value not in (*RELATION_TYPES, "NONE"):
            raise ValueError("unknown relation")  # a made-up label is invalid, not RELATED
        return value

    @field_validator("confidence")
    @classmethod
    def _confidence(cls, value: float | None) -> float | None:
        return None if value is None else min(1.0, max(0.0, value))

    @field_validator("explanation")
    @classmethod
    def _explanation(cls, value: str) -> str:
        return _WS.sub(" ", value).strip()[:MAX_EXPLANATION_CHARS]


class PairStatus(str, Enum):
    RELATED = "RELATED"  # a relation worth storing
    NONE = "NONE"  # the model (or our floor) says no usable relation
    FAILED = "FAILED"  # no usable reply; the stage retries next run


@dataclass(frozen=True)
class PairVerdict:
    status: PairStatus
    relation: str | None
    confidence: float | None
    explanation: str
    downgraded: bool
    model_version: str | None
    note: str  # short, free of paper text


def _conservative(verdict: VerdictModel, a: ClaimView, b: ClaimView) -> tuple[str, str]:
    """Return (relation, reason-for-downgrade or ""). Rule 5, in code."""
    if verdict.relation != "CONTRADICTS":
        return verdict.relation, ""
    da, db = _norm(a.dataset), _norm(b.dataset)
    ma, mb = _norm(a.metric), _norm(b.metric)
    if not verdict.comparable:
        reason = "model did not confirm the conditions are comparable"
    elif da and db and da != db:
        reason = "different datasets"
    elif ma and mb and ma != mb:
        reason = "different metrics"
    elif verdict.confidence is None or verdict.confidence < MIN_CONTRADICTION_CONFIDENCE:
        reason = "confidence too low for a contradiction"
    elif not (a.verified_excerpts and b.verified_excerpts):
        reason = "a claim has no verified evidence"
    else:
        return "CONTRADICTS", ""
    return "RELATED", reason


def _claim_block(label: str, c: ClaimView) -> str:
    lines = [f"{label} claim: {c.text}",
             f"{label} dataset: {c.dataset or 'unknown'}",
             f"{label} method: {c.methodology or 'unknown'}",
             f"{label} metric: {c.metric or 'unknown'}"]
    lines += [f'{label} quote: "{q}"' for q in c.verified_excerpts[:MAX_EXCERPTS_SHOWN]]
    return "\n".join(lines)


def _instructions() -> str:
    return (
        "You compare two claims from different research papers for a literature-monitoring "
        "mission. Be conservative: different datasets, methods, metrics or conditions are "
        "NOT contradictions. Choose one relation:\n"
        "SUPPORTS (B's finding agrees with A's), CONTRADICTS (they cannot both hold under "
        "the SAME dataset, metric and conditions), EXTENDS (B builds on or generalises A), "
        "RELATED (same topic, no clear agreement or conflict), NONE (unrelated).\n"
        "When unsure, answer RELATED with a low confidence. Reply with ONLY a JSON object:\n"
        '{"relation": "<SUPPORTS|CONTRADICTS|EXTENDS|RELATED|NONE>", "confidence": <0..1>, '
        '"comparable": <true only if dataset, metric and conditions clearly match>, '
        '"explanation": "<one or two sentences>"}'
    )


def _error_hint(exc: Exception) -> str:
    """Field names and error types only: `input` values may echo untrusted text."""
    if isinstance(exc, ValidationError):
        return "; ".join(f"{'.'.join(str(p) for p in e['loc']) or 'reply'}: {e['type']}"
                         for e in exc.errors()) or "invalid"
    return "not valid JSON"


def _parse(text: str) -> VerdictModel:
    return VerdictModel.model_validate(json.loads(text))


def _finish(verdict: VerdictModel, a: ClaimView, b: ClaimView, version: str | None) -> PairVerdict:
    relation, reason = _conservative(verdict, a, b)
    low = verdict.confidence is not None and verdict.confidence < MIN_KEEP_CONFIDENCE
    if relation == "NONE" or low:
        note = "below confidence floor" if low and relation != "NONE" else ""
        return PairVerdict(PairStatus.NONE, None, verdict.confidence, "", False, version, note)
    explanation = verdict.explanation
    if reason:
        explanation = f"{explanation} [Downgraded from CONTRADICTS: {reason}.]".strip()
    return PairVerdict(PairStatus.RELATED, relation, verdict.confidence,
                       explanation[:MAX_EXPLANATION_CHARS + 120], bool(reason), version, reason)


def classify_pair(
    router: LLMRouter, run_id: int, *, new: ClaimView, library: ClaimView
) -> PairVerdict:
    block = _claim_block("A", library) + "\n\n" + _claim_block("B", new)
    request = LLMRequest(instructions=_instructions(), untrusted_text=block, json_mode=True,
                         max_output_tokens=400, timeout_s=90.0)
    version: str | None = None

    def failed(note: str) -> PairVerdict:
        return PairVerdict(PairStatus.FAILED, None, None, "", False, version, note)

    try:
        response = router.generate(run_id, request, purpose="compare", tier=Tier.HARD)
        version = f"{response.provider}:{response.model}"
        try:
            return _finish(_parse(response.text), library, new, version)
        except (ValueError, ValidationError) as exc:
            bad, hint = response.text, _error_hint(exc)
        repair = LLMRequest(
            instructions=(request.instructions + f"\n\nYour previous reply was invalid ({hint}). "
                          "Reply again with ONLY the JSON object described above."),
            untrusted_text=block + "\n\nPrevious invalid reply:\n" + bad,
            json_mode=True, max_output_tokens=request.max_output_tokens,
            timeout_s=request.timeout_s,
        )
        response = router.generate(run_id, repair, purpose="compare_repair", tier=Tier.HARD)
        version = f"{response.provider}:{response.model}"
        try:
            return _finish(_parse(response.text), library, new, version)
        except (ValueError, ValidationError):
            return failed("model reply stayed invalid after one repair")
    except ProviderError as exc:
        return failed(f"model unavailable ({type(exc).__name__})")
