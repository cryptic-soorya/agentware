"""Relevance engine: cheap keyword filter, then ONE model call (score + reason).

Design, the "why":
- Plain values in, plain result out (no ORM rows, no database). The EVALUATE
  stage adapts papers to this function and stores the outcome, so this logic is
  testable alone.
- The model's reply is untrusted output (rule 3): it is parsed into a Pydantic
  model, gets ONE repair attempt, and if that fails the answer is UNSCORED.
  UNSCORED (not KEEP, not DISCARD) because a down model must not silently
  spend downstream budget on every paper, nor silently throw papers away. The
  stage leaves such papers undecided so a re-run can retry them (idempotent).
- Paper title and abstract travel only in `untrusted_text` (rule 2). The
  mission question and keywords are written by the mission's owner, so they sit
  in the trusted instructions.
- GateBlocked is never caught here: a block (stop flag, budget) is a decision
  for the orchestrator, not something to turn into "UNSCORED".
"""

import json
import re
from dataclasses import dataclass
from enum import Enum

from pydantic import BaseModel, Field, ValidationError, field_validator

from app.llm.provider import LLMRequest, ProviderError
from app.llm.router import LLMRouter, Tier

MAX_REASON_CHARS = 300  # reasons are shown in the UI and the audit trail
_WS = re.compile(r"\s+")


class Decision(str, Enum):
    KEEP = "KEEP"
    DISCARD = "DISCARD"
    UNSCORED = "UNSCORED"  # could not be judged; leave undecided and retry later


class Source(str, Enum):
    PREFILTER = "prefilter"  # decided without a model call
    MODEL = "model"
    FALLBACK = "fallback"  # model path failed; no judgement was made


class RelevanceVerdict(BaseModel):
    """What the model must return. Extra keys are ignored, not trusted."""

    score: float = Field(ge=0.0, le=1.0)  # also rejects NaN, since NaN fails ge/le
    reason: str = Field(min_length=1)

    @field_validator("reason")
    @classmethod
    def _tidy_reason(cls, value: str) -> str:
        value = _WS.sub(" ", value).strip()
        if not value:
            raise ValueError("reason is empty")
        return value[:MAX_REASON_CHARS]  # clip instead of rejecting a good answer


@dataclass(frozen=True)
class RelevanceResult:
    decision: Decision
    score: float | None  # None when no model judged it
    reason: str
    source: Source


def prefilter(keywords: list[str], title: str, abstract: str | None) -> str | None:
    """Return a discard reason, or None to let the paper through.

    Deliberately weak: it only drops a paper that mentions NONE of the mission
    keywords anywhere in its title or abstract. With no keywords it cannot
    judge, so everything passes. Trade-off: a relevant paper that uses
    different wording than every keyword is lost here, which is why the reason
    is recorded for review."""
    cleaned = [n for n in (_normalize(k) for k in keywords if k) if n]
    if not cleaned:
        return None
    # Padded with spaces so matches are whole words ("net" must not match
    # "network"), after the same normalisation on both sides.
    haystack = f" {_normalize(f'{title} {abstract or chr(32)}')} "
    if any(f" {k} " in haystack for k in cleaned):
        return None
    return "no mission keyword appears in the title or abstract"


def _normalize(text: str) -> str:
    """Lowercase, split on anything non-alphanumeric, and crudely singularise.

    Found by a live run (BUG-001 in bugs.md): plain substring matching made the
    keyword "graph neural networks" miss "Graph Neural Network-Based", and 4 of
    5 real on-topic papers were discarded. So hyphens count as spaces and a
    trailing plural "s" is dropped. Crude on purpose: no stemming library, and
    irregular forms or abbreviations ("GNNs") still miss, which is why the
    prefilter stays weak and the model makes the real call."""
    tokens = re.findall(r"[a-z0-9]+", text.lower())
    return " ".join(t[:-1] if len(t) > 3 and t.endswith("s") and not t.endswith("ss") else t
                    for t in tokens)


def _instructions(research_question: str, keywords: list[str]) -> str:
    return (
        "You judge whether one research paper is relevant to a research mission.\n"
        f"Mission question: {research_question}\n"
        f"Mission keywords: {', '.join(keywords) if keywords else '(none)'}\n"
        "Score from 0.0 (unrelated) to 1.0 (directly addresses the mission). "
        "Judge only from the paper text provided.\n"
        'Reply with ONLY a JSON object: {"score": <number 0 to 1>, '
        '"reason": "<one short sentence>"}'
    )


def _paper_block(title: str, abstract: str | None) -> str:
    body = abstract.strip() if abstract and abstract.strip() else "(no abstract available)"
    return f"Title: {title}\nAbstract: {body}"


def _error_hint(exc: Exception) -> str:
    """Describe what was wrong using field names and error types only. Never
    include `input` values: they may echo untrusted text."""
    if isinstance(exc, ValidationError):
        parts = [f"{'.'.join(str(p) for p in e['loc']) or 'reply'}: {e['type']}"
                 for e in exc.errors()]
        return "; ".join(parts) or "invalid"
    return "not valid JSON"


def _parse(text: str) -> RelevanceVerdict:
    # json.loads first so a non-JSON reply and a wrong-shape reply are both
    # reported as errors the repair step can describe.
    return RelevanceVerdict.model_validate(json.loads(text))


def assess_relevance(
    router: LLMRouter,
    run_id: int,
    *,
    research_question: str,
    keywords: list[str],
    threshold: float,
    title: str,
    abstract: str | None,
) -> RelevanceResult:
    miss = prefilter(keywords, title, abstract)
    if miss is not None:
        return RelevanceResult(Decision.DISCARD, None, miss, Source.PREFILTER)

    request = LLMRequest(
        instructions=_instructions(research_question, keywords),
        untrusted_text=_paper_block(title, abstract),
        json_mode=True,
        max_output_tokens=200,
    )
    try:
        reply = router.generate(run_id, request, purpose="relevance", tier=Tier.SMALL).text
        try:
            verdict = _parse(reply)
        except (ValueError, ValidationError) as exc:  # JSONDecodeError is a ValueError
            verdict = _repair(router, run_id, request, reply, exc)
    except ProviderError as exc:  # includes AllProvidersFailed
        return RelevanceResult(
            Decision.UNSCORED, None, f"model unavailable ({type(exc).__name__})", Source.FALLBACK
        )
    if verdict is None:
        return RelevanceResult(
            Decision.UNSCORED, None, "model reply stayed invalid after one repair", Source.FALLBACK
        )
    decision = Decision.KEEP if verdict.score >= threshold else Decision.DISCARD
    return RelevanceResult(decision, verdict.score, verdict.reason, Source.MODEL)


def _repair(
    router: LLMRouter, run_id: int, original: LLMRequest, bad_reply: str, exc: Exception
) -> RelevanceVerdict | None:
    """One repair attempt, no more (rule 3). The bad reply goes back inside the
    fence because the model may have echoed untrusted paper text into it."""
    repair = LLMRequest(
        instructions=(
            original.instructions
            + f"\n\nYour previous reply was invalid ({_error_hint(exc)}). "
            "Reply again with ONLY the JSON object described above."
        ),
        untrusted_text=original.untrusted_text + "\n\nPrevious invalid reply:\n" + bad_reply,
        json_mode=True,
        max_output_tokens=original.max_output_tokens,
    )
    reply = router.generate(run_id, repair, purpose="relevance_repair", tier=Tier.SMALL).text
    try:
        return _parse(reply)
    except (ValueError, ValidationError):
        return None
