"""Structured paper analysis: one model call, validated, never trusted.

Design, the "why":
- Plain values in, plain result out (no ORM, no database), same as relevance.py.
  The ANALYZE stage adapts papers to this function and stores the outcome.
- The model's reply is untrusted output (rule 3): parsed into a Pydantic model,
  ONE repair attempt, then a PARTIAL fallback that keeps whichever fields are
  individually valid. If nothing usable survives the result is FAILED and the
  stage leaves the paper for a later run. Never a crash, never invented content.
- Paper text travels only in `untrusted_text` (rule 2). The prompt also tells
  the model to leave a field empty rather than guess: later stages (claims)
  build on these findings, so an empty field is better than a made-up one.
- `abstract_only` is set when no full text was supplied, so the stored analysis
  is marked lower confidence (plan s9: PDF inaccessible).
- Long papers are cut to MAX_PROMPT_CHARS and the result says so
  (`text_truncated`); the cut is never hidden.
- GateBlocked is never caught: a block (stop flag, budget) belongs to the
  orchestrator, not to this function.
"""

import json
import re
from dataclasses import dataclass
from enum import Enum

from pydantic import BaseModel, Field, ValidationError, field_validator

from app.llm.provider import LLMRequest, ProviderError
from app.llm.router import LLMRouter, Tier

# About 6k tokens of paper text. A guess sized for a small local model; the
# real limit should be tuned from logged token use.
MAX_PROMPT_CHARS = 24_000
MAX_TEXT_FIELD_CHARS = 1_500  # problem / methodology
MAX_ITEM_CHARS = 400  # one list entry
MAX_ITEMS = 12  # entries per list
_WS = re.compile(r"\s+")

_TEXT_FIELDS = ("problem", "methodology")
_LIST_FIELDS = ("key_findings", "limitations", "future_work", "datasets", "metrics")


def _tidy(value: str, limit: int) -> str:
    # Clip instead of rejecting: a long but good answer should not cost a repair call.
    return _WS.sub(" ", value).strip()[:limit]


class PaperAnalysisModel(BaseModel):
    """What the model must return. Extra keys are ignored, not trusted."""

    problem: str = Field(min_length=1)
    methodology: str = ""
    key_findings: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    future_work: list[str] = Field(default_factory=list)
    datasets: list[str] = Field(default_factory=list)
    metrics: list[str] = Field(default_factory=list)

    @field_validator("problem", "methodology")
    @classmethod
    def _tidy_text(cls, value: str) -> str:
        return _tidy(value, MAX_TEXT_FIELD_CHARS)

    @field_validator(*_LIST_FIELDS)
    @classmethod
    def _tidy_list(cls, value: list[str]) -> list[str]:
        items = (_tidy(v, MAX_ITEM_CHARS) for v in value)
        return [i for i in items if i][:MAX_ITEMS]  # drop blanks, cap the count

    @field_validator("problem")
    @classmethod
    def _problem_not_blank(cls, value: str) -> str:
        if not value:
            raise ValueError("problem is empty")
        return value


class AnalysisStatus(str, Enum):
    OK = "OK"
    PARTIAL = "PARTIAL"  # some fields were salvaged from an invalid reply
    FAILED = "FAILED"  # nothing usable; leave the paper for a later run


@dataclass(frozen=True)
class AnalysisResult:
    status: AnalysisStatus
    analysis: PaperAnalysisModel | None
    abstract_only: bool
    text_truncated: bool
    model_version: str | None  # "provider:model" of the last reply, for the audit trail
    note: str  # short, free of paper text: why it is PARTIAL or FAILED


def _instructions(research_question: str, abstract_only: bool) -> str:
    scope = (
        "Only the title and abstract are available, so many fields will be empty."
        if abstract_only else "The full paper text is provided (it may be cut short)."
    )
    return (
        "You analyse one research paper for a literature-monitoring mission.\n"
        f"Mission question: {research_question}\n"
        f"{scope}\n"
        "Use ONLY what the paper text says. If something is not stated, use an "
        "empty string or empty list. Do not guess and do not add outside knowledge.\n"
        "Reply with ONLY a JSON object with these keys:\n"
        '{"problem": "<what problem the paper tackles>", '
        '"methodology": "<how, in 1-3 sentences>", '
        '"key_findings": ["<result>"], "limitations": ["<stated limitation>"], '
        '"future_work": ["<stated future work>"], '
        '"datasets": ["<dataset name>"], "metrics": ["<metric name>"]}'
    )


def _paper_block(title: str, abstract: str | None, full_text: str | None) -> tuple[str, bool]:
    """Build the fenced paper text. Returns (text, truncated)."""
    body = full_text.strip() if full_text and full_text.strip() else (abstract or "").strip()
    body = body or "(no text available)"
    truncated = len(body) > MAX_PROMPT_CHARS
    return f"Title: {title}\nText: {body[:MAX_PROMPT_CHARS]}", truncated


def _error_hint(exc: Exception) -> str:
    """Field names and error types only. Never `input` values: they may echo
    untrusted text."""
    if isinstance(exc, ValidationError):
        parts = [f"{'.'.join(str(p) for p in e['loc']) or 'reply'}: {e['type']}"
                 for e in exc.errors()]
        return "; ".join(parts) or "invalid"
    return "not valid JSON"


def _parse(text: str) -> PaperAnalysisModel:
    return PaperAnalysisModel.model_validate(json.loads(text))


def _salvage(text: str) -> PaperAnalysisModel | None:
    """Keep the fields that validate on their own. A reply with a good `problem`
    and a broken `datasets` is still worth storing, marked PARTIAL, instead of
    throwing the whole paper away. Needs a valid `problem` to count."""
    try:
        raw = json.loads(text)
    except ValueError:
        return None
    if not isinstance(raw, dict):
        return None
    kept: dict[str, object] = {}
    for key in (*_TEXT_FIELDS, *_LIST_FIELDS):
        if key not in raw:
            continue
        try:
            # Validate one field at a time against a model that has only a valid problem.
            PaperAnalysisModel.model_validate({"problem": "x", key: raw[key]})
        except ValidationError:
            continue
        kept[key] = raw[key]
    try:
        return PaperAnalysisModel.model_validate(kept)
    except ValidationError:
        return None  # no usable `problem`


def analyze_paper(
    router: LLMRouter,
    run_id: int,
    *,
    research_question: str,
    title: str,
    abstract: str | None,
    full_text: str | None,
) -> AnalysisResult:
    abstract_only = not (full_text and full_text.strip())
    block, truncated = _paper_block(title, abstract, full_text)
    request = LLMRequest(
        instructions=_instructions(research_question, abstract_only),
        untrusted_text=block,
        json_mode=True,
        max_output_tokens=900,
        timeout_s=120.0,  # a long paper on a local model is slower than relevance
    )
    version: str | None = None

    def result(status: AnalysisStatus, analysis: PaperAnalysisModel | None, note: str) -> AnalysisResult:
        return AnalysisResult(status, analysis, abstract_only, truncated, version, note)

    try:
        response = router.generate(run_id, request, purpose="analysis", tier=Tier.HARD)
        version = f"{response.provider}:{response.model}"
        try:
            return result(AnalysisStatus.OK, _parse(response.text), "")
        except (ValueError, ValidationError) as exc:  # JSONDecodeError is a ValueError
            bad, hint = response.text, _error_hint(exc)
        repair = LLMRequest(
            instructions=(request.instructions + f"\n\nYour previous reply was invalid ({hint}). "
                          "Reply again with ONLY the JSON object described above."),
            # The bad reply goes back inside the fence: it may echo paper text.
            untrusted_text=block + "\n\nPrevious invalid reply:\n" + bad,
            json_mode=True,
            max_output_tokens=request.max_output_tokens,
            timeout_s=request.timeout_s,
        )
        response = router.generate(run_id, repair, purpose="analysis_repair", tier=Tier.HARD)
        version = f"{response.provider}:{response.model}"
        try:
            return result(AnalysisStatus.OK, _parse(response.text), "")
        except (ValueError, ValidationError):
            salvaged = _salvage(response.text)
    except ProviderError as exc:  # includes AllProvidersFailed
        return result(AnalysisStatus.FAILED, None, f"model unavailable ({type(exc).__name__})")
    if salvaged is None:
        return result(AnalysisStatus.FAILED, None, "model reply stayed invalid after one repair")
    return result(AnalysisStatus.PARTIAL, salvaged, "some fields were invalid and were dropped")
