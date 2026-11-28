"""Reading brief generator: deterministic facts, model-written prose only.

Design, the "why":
- Everything a reader may rely on is built WITHOUT the model: which papers are
  in the brief, their reading order, the verified / unverified labels on claims,
  the "potential" labels on relations and the collection-level observations.
  The model only writes short prose (summary, one "why it matters" line per
  paper, next questions). So a hostile abstract can change a sentence, never the
  ranking or a label (rule 2), and a model outage still yields a brief (rule 3).
- The reply is validated into Pydantic, gets ONE repair, then falls back to a
  template. Prose containing links, images or absolute "nobody has researched
  this" claims is rejected like any other invalid reply (rules 3 and 5), because
  we render that prose into the brief ourselves.
- Which papers belong to a run: papers carry no run id, so a paper is "in" the
  run's brief when its analysis was saved at or after the run started. A re-run
  therefore briefs only what is new, and a paper is never briefed twice.
- Claims are optional: with none, the claims/relations sections say so and the
  brief is built from the analyses alone.
- GateBlocked is never caught here; a block belongs to the orchestrator.
"""

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone

from pydantic import BaseModel, Field, ValidationError, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import (
    Claim, ClaimRelation, Evidence, Mission, Paper, PaperAnalysis, ResearchRun,
)
from app.llm.provider import LLMRequest, ProviderError
from app.llm.router import LLMRouter, Tier

MAX_BRIEF_PAPERS = 20
MAX_CLAIMS_PER_PAPER = 5
MAX_RELATIONS = 10
MAX_SUMMARY_CHARS = 1_200
MAX_REASON_CHARS = 300
MAX_QUESTIONS = 5
MAX_QUESTION_CHARS = 250
MAX_EXCERPT_CHARS = 300
_WS = re.compile(r"\s+")

# Prose is rendered into the brief by us, so anything that could smuggle in a
# link, an image or an absolute research claim makes the reply invalid.
_FORBIDDEN = re.compile(
    r"https?://|www\.|!\[|\]\(|<\s*/?\s*(script|img|a)\b"
    r"|\b(nobody|no one|no-one)\s+(has|have)\b|\bnever\s+(been\s+)?(researched|studied|explored)\b"
    r"|\bhas\s+not\s+been\s+(researched|studied)\b|\bunexplored\s+by\s+(anyone|researchers)\b",
    re.IGNORECASE,
)


def _tidy(value: str, limit: int) -> str:
    return _WS.sub(" ", value).strip()[:limit]


@dataclass(frozen=True)
class ClaimInfo:
    claim_id: int
    text: str
    confidence: float | None
    verified: bool  # True only when some evidence row is VERIFIED
    excerpt: str | None  # a verified excerpt, when there is one


@dataclass(frozen=True)
class PaperInfo:
    paper_id: int
    external_id: str
    title: str
    relevance: float | None
    novelty: float | None
    abstract_only: bool
    problem: str
    key_findings: list[str]
    limitations: list[str]
    future_work: list[str]
    datasets: list[str]
    claims: list[ClaimInfo] = field(default_factory=list)


@dataclass(frozen=True)
class RelationInfo:
    relation_type: str
    confidence: float | None
    explanation: str
    claim_a: str
    paper_a: str
    claim_b: str
    paper_b: str
    both_verified: bool


@dataclass(frozen=True)
class BriefInput:
    run_id: int
    mission_id: int
    mission_name: str
    research_question: str
    papers: list[PaperInfo]
    relations: list[RelationInfo]


class BriefProse(BaseModel):
    """What the model must return. Extra keys are ignored."""

    executive_summary: str = Field(min_length=1)
    paper_reasons: dict[int, str] = Field(default_factory=dict)  # paper_id -> why it matters
    next_questions: list[str] = Field(default_factory=list)

    @field_validator("executive_summary")
    @classmethod
    def _summary(cls, v: str) -> str:
        v = _tidy(v, MAX_SUMMARY_CHARS)
        if not v:
            raise ValueError("empty summary")
        if _FORBIDDEN.search(v):
            raise ValueError("forbidden content in summary")
        return v

    @field_validator("paper_reasons")
    @classmethod
    def _reasons(cls, v: dict[int, str]) -> dict[int, str]:
        out = {}
        for pid, reason in v.items():
            reason = _tidy(reason, MAX_REASON_CHARS)
            if _FORBIDDEN.search(reason):
                raise ValueError("forbidden content in a reason")
            if reason:
                out[pid] = reason
        return out

    @field_validator("next_questions")
    @classmethod
    def _questions(cls, v: list[str]) -> list[str]:
        items = [_tidy(q, MAX_QUESTION_CHARS) for q in v]
        items = [q for q in items if q][:MAX_QUESTIONS]
        if any(_FORBIDDEN.search(q) for q in items):
            raise ValueError("forbidden content in a question")
        return items


@dataclass(frozen=True)
class BriefResult:
    content: str  # Markdown
    used_llm: bool
    paper_count: int
    note: str  # short, free of paper text: why the template fallback was used


# ---------- loading (plain values out of the database) ----------

def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)  # SQLite drops tzinfo


def _signals(p: PaperInfo) -> tuple[float, int]:
    """Ranking score and verified-claim count. Relevance and novelty dominate,
    verified claims add a little, abstract-only analyses lose a little."""
    verified = sum(1 for c in p.claims if c.verified)
    score = (0.6 * (p.relevance or 0.0) + 0.2 * (p.novelty or 0.0)
             + 0.1 * min(verified, 3) / 3 + (0.0 if p.abstract_only else 0.1))
    return score, verified


def rank_papers(papers: list[PaperInfo]) -> list[PaperInfo]:
    """Ties break on id so the order is stable across re-runs."""
    return sorted(papers, key=lambda p: (-_signals(p)[0], p.paper_id))


def load_brief_input(session_factory: sessionmaker[Session], run_id: int) -> BriefInput:
    with session_factory() as s:
        run = s.get(ResearchRun, run_id)
        mission = s.get(Mission, run.mission_id)
        started = _aware(run.started_at)
        rows = s.execute(
            select(Paper, PaperAnalysis).join(PaperAnalysis, PaperAnalysis.paper_id == Paper.id)
            .where(Paper.status == "ACTIVE").order_by(Paper.id)
        ).all()
        rows = [(p, a) for p, a in rows if _aware(a.created_at) >= started]
        claims = _load_claims(s, [p.id for p, _ in rows])
        papers = [
            PaperInfo(p.id, p.external_id, p.title, p.relevance_score, p.novelty_score,
                      a.abstract_only, a.problem or "", list(a.key_findings or []),
                      list(a.limitations or []), list(a.future_work or []),
                      list(a.datasets or []), claims.get(p.id, []))
            for p, a in rows
        ]
        papers = rank_papers(papers)[:MAX_BRIEF_PAPERS]
        relations = _load_relations(s, [p.paper_id for p in papers])
        return BriefInput(run_id, mission.id, mission.name, mission.research_question,
                          papers, relations)


def _load_claims(s: Session, paper_ids: list[int]) -> dict[int, list[ClaimInfo]]:
    if not paper_ids:
        return {}
    evidence: dict[int, list[Evidence]] = {}
    for ev in s.scalars(select(Evidence).where(Evidence.paper_id.in_(paper_ids))):
        evidence.setdefault(ev.claim_id, []).append(ev)
    out: dict[int, list[ClaimInfo]] = {}
    for c in s.scalars(select(Claim).where(Claim.paper_id.in_(paper_ids)).order_by(Claim.id)):
        verified = [e for e in evidence.get(c.id, []) if e.verification_status == "VERIFIED"]
        out.setdefault(c.paper_id, []).append(ClaimInfo(
            c.id, c.claim_text, c.confidence, bool(verified),
            verified[0].excerpt if verified else None))
    return out


def _claim_verified(s: Session, claim_id: int) -> bool:
    return s.scalar(select(Evidence.id).where(
        Evidence.claim_id == claim_id, Evidence.verification_status == "VERIFIED").limit(1)
    ) is not None


def _load_relations(s: Session, paper_ids: list[int]) -> list[RelationInfo]:
    if not paper_ids:
        return []
    mine = select(Claim.id).where(Claim.paper_id.in_(paper_ids))
    rels = s.scalars(select(ClaimRelation).where(
        ClaimRelation.claim_id_a.in_(mine) | ClaimRelation.claim_id_b.in_(mine)
    ).order_by(ClaimRelation.id).limit(MAX_RELATIONS)).all()
    out = []
    for r in rels:
        a, b = s.get(Claim, r.claim_id_a), s.get(Claim, r.claim_id_b)
        if a is None or b is None:
            continue
        pa, pb = s.get(Paper, a.paper_id), s.get(Paper, b.paper_id)
        out.append(RelationInfo(
            r.relation_type, r.confidence, r.explanation or "", a.claim_text,
            pa.title if pa else "?", b.claim_text, pb.title if pb else "?",
            _claim_verified(s, a.id) and _claim_verified(s, b.id)))
    return out


# ---------- prose: model first, template as the floor ----------

def _paper_block(inp: BriefInput) -> str:
    lines = []
    for p in inp.papers:
        lines.append(
            f"[paper {p.paper_id}] Title: {_tidy(p.title, 200)}\n"
            f"Problem: {_tidy(p.problem, 300)}\n"
            f"Findings: {_tidy('; '.join(p.key_findings[:3]), 400)}\n"
            f"Basis: {'abstract only' if p.abstract_only else 'full text'}")
    return "\n\n".join(lines)


def _instructions(inp: BriefInput) -> str:
    return (
        "You write the prose of a reading brief for a literature-monitoring mission.\n"
        f"Mission question: {_tidy(inp.research_question, 400)}\n"
        "The papers below are already ranked; do not reorder them. Use ONLY what "
        "the papers say. Write about the papers in this collection only; never say "
        "nobody has researched something. No links, no markdown.\n"
        "Reply with ONLY a JSON object:\n"
        '{"executive_summary": "<2-4 sentences>", '
        '"paper_reasons": {"<paper id>": "<one sentence: why this paper matters for the mission>"}, '
        '"next_questions": ["<follow-up question>"]}'
    )


def _parse(text: str) -> BriefProse:
    return BriefProse.model_validate(json.loads(text))


def _hint(exc: Exception) -> str:
    """Field names and error types only; never input values (they may echo untrusted text)."""
    if isinstance(exc, ValidationError):
        return "; ".join(f"{'.'.join(str(p) for p in e['loc']) or 'reply'}: {e['type']}"
                         for e in exc.errors()) or "invalid"
    return "not valid JSON"


def _model_prose(router: LLMRouter, run_id: int, inp: BriefInput) -> tuple[BriefProse | None, str]:
    block = _paper_block(inp)
    request = LLMRequest(instructions=_instructions(inp), untrusted_text=block, json_mode=True,
                         max_output_tokens=900, timeout_s=120.0)
    try:
        response = router.generate(run_id, request, purpose="brief", tier=Tier.SMALL)
        try:
            return _parse(response.text), ""
        except (ValueError, ValidationError) as exc:
            bad, hint = response.text, _hint(exc)
        repair = LLMRequest(
            instructions=(request.instructions + f"\n\nYour previous reply was invalid ({hint}). "
                          "Reply again with ONLY the JSON object described above."),
            untrusted_text=block + "\n\nPrevious invalid reply:\n" + bad,
            json_mode=True, max_output_tokens=request.max_output_tokens,
            timeout_s=request.timeout_s)
        response = router.generate(run_id, repair, purpose="brief_repair", tier=Tier.SMALL)
        try:
            return _parse(response.text), ""
        except (ValueError, ValidationError):
            return None, "model reply stayed invalid after one repair"
    except ProviderError as exc:  # includes AllProvidersFailed
        return None, f"model unavailable ({type(exc).__name__})"


def _template_prose(inp: BriefInput) -> BriefProse:
    n = len(inp.papers)
    summary = (f"This run added {n} analysed paper{'s' if n != 1 else ''} to the monitored "
               f"collection for the mission \"{_tidy(inp.mission_name, 100)}\".")
    if n:
        summary += f" The highest-ranked is \"{_tidy(inp.papers[0].title, 150)}\"."
    questions: list[str] = []
    for p in inp.papers:
        for item in p.future_work:
            q = f"Authors' stated future work: {_tidy(item, 200)}"
            if len(questions) < MAX_QUESTIONS and q not in questions:
                questions.append(q)
    # construct, not validate: the text is ours, and the guard words are for model output.
    return BriefProse.model_construct(executive_summary=summary, paper_reasons={},
                                      next_questions=questions)


def _template_reason(p: PaperInfo) -> str:
    _, verified = _signals(p)
    parts = [f"relevance {p.relevance:.2f}" if p.relevance is not None else "relevance not scored"]
    if p.novelty is not None:
        parts.append(f"novelty {p.novelty:.2f}")
    if verified:
        parts.append(f"{verified} claim{'s' if verified != 1 else ''} with verified evidence")
    if p.abstract_only:
        parts.append("analysed from the abstract only (lower confidence)")
    return ", ".join(parts).capitalize() + "."


# ---------- collection-level observations (deterministic, never absolute) ----------

def collection_observations(papers: list[PaperInfo]) -> list[str]:
    n = len(papers)
    if n < 2:
        return ["Too few papers in this run to say anything about the monitored collection."]
    scope = f"Among the {n} papers in this brief"
    notes = []
    no_ds = sum(1 for p in papers if not p.datasets)
    if no_ds:
        notes.append(f"{scope}, {no_ds} state no dataset, so their results are hard to compare.")
    no_lim = sum(1 for p in papers if not p.limitations)
    if no_lim:
        notes.append(f"{scope}, {no_lim} state no limitations.")
    abs_only = sum(1 for p in papers if p.abstract_only)
    if abs_only:
        notes.append(f"{scope}, {abs_only} were analysed from the abstract only.")
    return notes or [f"{scope}, no collection-level gaps were detected by these simple checks."]


# ---------- rendering ----------

def _md(text: str) -> str:
    """One line of text, so untrusted values cannot start new markdown blocks."""
    return _WS.sub(" ", text).strip()


def _render_claim(c: ClaimInfo) -> str:
    conf = f" (confidence {c.confidence:.2f})" if c.confidence is not None else ""
    if c.verified:
        quote = f' Evidence: "{_md(c.excerpt or "")[:MAX_EXCERPT_CHARS]}"'
        return f"- [VERIFIED] {_md(c.text)}{conf}.{quote}"
    return f"- [UNVERIFIED] {_md(c.text)}{conf}. No verified evidence excerpt was found."


def render_markdown(inp: BriefInput, prose: BriefProse, used_llm: bool) -> str:
    out = [f"# Reading brief: {_md(inp.mission_name)}", "",
           f"Mission question: {_md(inp.research_question)}", "",
           "## Executive summary", prose.executive_summary, "",
           "## Reading order"]
    if not inp.papers:
        out.append("No newly analysed papers in this run.")
    for rank, p in enumerate(inp.papers, 1):
        reason = prose.paper_reasons.get(p.paper_id) or _template_reason(p)
        basis = "abstract only" if p.abstract_only else "full text"
        out += ["", f"### {rank}. {_md(p.title)}",
                f"arXiv {_md(p.external_id)} | basis: {basis}",
                f"Why read it: {reason}",
                f"Signals: {_template_reason(p)}"]
        if p.key_findings:
            out.append("Key findings: " + "; ".join(_md(f) for f in p.key_findings[:3]))
        if p.claims:
            out += ["Claims:"] + [_render_claim(c) for c in p.claims[:MAX_CLAIMS_PER_PAPER]]
    out += ["", "## Claims and relations"]
    if not any(p.claims for p in inp.papers):
        out.append("No claims were extracted in this run, so no claim-level comparison is shown.")
    elif not inp.relations:
        out.append("No relations between claims were recorded.")
    for r in inp.relations:
        conf = f"confidence {r.confidence:.2f}" if r.confidence is not None else "confidence unknown"
        caveat = "" if r.both_verified else " At least one claim lacks verified evidence."
        out.append(f"- Potential {r.relation_type.lower()} ({conf}): \"{_md(r.claim_a)}\" "
                   f"({_md(r.paper_a)}) vs \"{_md(r.claim_b)}\" ({_md(r.paper_b)}). "
                   f"{_md(r.explanation)}{caveat}")
    out += ["", "## Observations about this collection"]
    out += [f"- {n}" for n in collection_observations(inp.papers)]
    out += ["", "## Suggested next questions"]
    out += [f"- {q}" for q in prose.next_questions] or ["- None suggested."]
    out += ["", "---",
            "Prose written by the model and checked by rules." if used_llm
            else "Prose generated from a template (model unavailable or invalid)."]
    return "\n".join(out) + "\n"


def build_brief(router: LLMRouter, run_id: int, inp: BriefInput) -> BriefResult:
    """Always returns a brief. With no papers there is nothing to write, so the
    model is not called at all."""
    if not inp.papers:
        return BriefResult(render_markdown(inp, _template_prose(inp), False), False, 0,
                           "no papers in this run")
    prose, note = _model_prose(router, run_id, inp)
    if prose is not None:  # drop reasons for ids we never sent
        known = {p.paper_id for p in inp.papers}
        prose = BriefProse.model_construct(
            executive_summary=prose.executive_summary,
            paper_reasons={k: v for k, v in prose.paper_reasons.items() if k in known},
            next_questions=prose.next_questions)
    content = render_markdown(inp, prose or _template_prose(inp), prose is not None)
    return BriefResult(content, prose is not None, len(inp.papers), note)
