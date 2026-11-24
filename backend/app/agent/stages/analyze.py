"""ANALYZE stage: turn each paper's text into a validated, stored analysis.

Why this shape:
- Work list = ACTIVE papers at stage EXTRACTED (full text saved by the EXTRACT
  stage) or ABSTRACT_ONLY (PDF fallback), oldest first, capped at the paper
  budget. Moving a paper to ANALYZED makes a re-run idempotent.
- "Save the analysis" and "advance the stage" are ONE transaction. Two commits
  could crash in between, leaving an analysis row on a paper still at EXTRACTED;
  the unique `paper_id` would then break every re-run. The stage UPDATE runs
  first, guarded by `WHERE stage = <expected>`: if it matches nothing, another
  worker already handled the paper and we write nothing.
- Failure policy mirrors fulltext.py:
  * FAILED (model down, reply invalid after one repair): the paper stays put,
    `errors` goes up, the event is audited, and the next run retries.
  * PARTIAL (some fields salvaged): stored and audited with status "partial".
    It is the designed fallback, so it is NOT counted in `errors`.
  * EXTRACTED paper whose text file is missing or unreadable: retrying cannot
    bring the file back, so the abstract is analysed and the row is marked
    `abstract_only` (lower confidence), audited as a fallback.
- `papers_processed` is not counted here: EVALUATE already counted each paper
  once against the cap.
- The model call (and the file read) run in a worker thread so a slow model
  cannot freeze the event loop and with it the kill switch.
- GateBlocked is always re-raised: a block (stop flag, budget) belongs to the
  orchestrator. Audit messages carry ids and counts only; the model's output and
  any paper text stay out of them.
"""

import asyncio
import logging
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select, update

from app.agent.audit import EventType
from app.agent.orchestrator import StageContext, StageFn
from app.agent.safety_gate import GateBlocked
from app.agent.stages.fulltext import ABSTRACT_ONLY, EXTRACTED, text_path_for
from app.agent.state import RunState
from app.analysis.paper_analysis import AnalysisResult, AnalysisStatus, analyze_paper
from app.config import Settings
from app.db.models import Mission, Paper, PaperAnalysis, ResearchRun
from app.llm.router import LLMRouter

logger = logging.getLogger(__name__)

STEP = "ANALYZE"
ANALYZED = "ANALYZED"


@dataclass(frozen=True)
class _Work:
    """Plain values copied out of the database so no ORM object crosses a thread."""

    paper_id: int
    external_id: str
    stage: str
    title: str
    abstract: str | None
    local_path: str | None


def _load_question(ctx: StageContext) -> str:
    with ctx.session_factory() as session:
        run = session.get(ResearchRun, ctx.run_id)
        return session.get(Mission, run.mission_id).research_question


def _load_work(ctx: StageContext, limit: int) -> list[_Work]:
    with ctx.session_factory() as session:
        rows = session.execute(
            select(Paper.id, Paper.external_id, Paper.stage, Paper.title, Paper.abstract,
                   Paper.local_path)
            .where(Paper.status == "ACTIVE", Paper.stage.in_((EXTRACTED, ABSTRACT_ONLY)))
            .order_by(Paper.id)
            .limit(limit)
        ).all()
    return [_Work(r.id, r.external_id, r.stage, r.title, r.abstract, r.local_path) for r in rows]


def _read_text(work: _Work) -> str | None:
    """Full text for an EXTRACTED paper, or None when there is none to read.
    ABSTRACT_ONLY papers never touch the disk."""
    if work.stage != EXTRACTED or not work.local_path:
        return None
    try:
        return text_path_for(Path(work.local_path)).read_text(encoding="utf-8")
    except OSError:
        return None  # missing or unreadable: the caller falls back to the abstract


def _analyze(router: LLMRouter, run_id: int, question: str, work: _Work) -> tuple[AnalysisResult, bool]:
    """Runs in a worker thread. Returns the result and whether the text file was
    expected but missing (so the stage can audit the fallback)."""
    text = _read_text(work)
    text_missing = work.stage == EXTRACTED and text is None
    result = analyze_paper(
        router, run_id, research_question=question,
        title=work.title, abstract=work.abstract, full_text=text,
    )
    return result, text_missing


def _save(ctx: StageContext, work: _Work, result: AnalysisResult) -> bool:
    """Advance the stage and store the analysis in one transaction. False means
    nothing was written (the paper was moved on by someone else)."""
    assert result.analysis is not None  # callers only save OK or PARTIAL results
    a = result.analysis
    with ctx.session_factory() as session:
        moved = session.execute(
            update(Paper).where(Paper.id == work.paper_id, Paper.stage == work.stage)
            .values(stage=ANALYZED)
        )
        if moved.rowcount != 1:
            session.rollback()
            return False
        session.add(PaperAnalysis(
            paper_id=work.paper_id, problem=a.problem, methodology=a.methodology,
            key_findings=a.key_findings, limitations=a.limitations, future_work=a.future_work,
            datasets=a.datasets, metrics=a.metrics, abstract_only=result.abstract_only,
            model_version=result.model_version,
        ))
        session.commit()
    return True


def _count_error(ctx: StageContext) -> None:
    with ctx.session_factory() as session:
        session.execute(
            update(ResearchRun).where(ResearchRun.id == ctx.run_id)
            .values(errors=ResearchRun.errors + 1)
        )
        session.commit()


def _audit_failure(ctx: StageContext, work: _Work, why: str) -> None:
    _count_error(ctx)
    ctx.audit.record(
        ctx.run_id, EventType.ERROR, step=STEP, status="error",
        message=f"paper {work.paper_id} left unanalysed, will retry next run: {why}",
        metadata={"paper_id": work.paper_id, "external_id": work.external_id},
    )


def make_analyze_stage(router: LLMRouter, settings: Settings) -> dict[RunState, StageFn]:
    async def analyze(ctx: StageContext) -> None:
        question = _load_question(ctx)
        counts = {"ok": 0, "partial": 0, "failed": 0}
        for work in _load_work(ctx, settings.max_papers_per_run):
            try:
                # GateBlocked (stop flag, budgets) propagates to the orchestrator.
                result, text_missing = await asyncio.to_thread(_analyze, router, ctx.run_id,
                                                               question, work)
            except GateBlocked:
                raise
            except Exception as exc:  # one bad paper must not end the run (rule 3)
                logger.exception("analysing paper %s failed", work.paper_id)
                _audit_failure(ctx, work, f"unexpected {type(exc).__name__}")
                counts["failed"] += 1
                continue
            if result.status is AnalysisStatus.FAILED:
                _audit_failure(ctx, work, result.note)  # note holds no paper text
                counts["failed"] += 1
                continue
            try:
                saved = _save(ctx, work, result)
            except Exception as exc:  # e.g. a database error on this one paper
                logger.exception("saving analysis for paper %s failed", work.paper_id)
                _audit_failure(ctx, work, f"could not save ({type(exc).__name__})")
                counts["failed"] += 1
                continue
            if not saved:
                continue  # moved on elsewhere meanwhile; nothing to record
            counts[result.status.value.lower()] += 1
            if text_missing:
                ctx.audit.record(
                    ctx.run_id, EventType.DECISION, step=STEP, status="fallback",
                    message=f"paper {work.paper_id} text file missing, analysed abstract only",
                    metadata={"paper_id": work.paper_id, "external_id": work.external_id},
                )
            ctx.audit.record(
                ctx.run_id, EventType.DECISION, step=STEP,
                status="ok" if result.status is AnalysisStatus.OK else "partial",
                message=f"paper {work.paper_id} analysed ({result.status.value})",
                metadata={"paper_id": work.paper_id, "external_id": work.external_id,
                          "status": result.status.value, "abstract_only": result.abstract_only,
                          "text_truncated": result.text_truncated,
                          "model_version": result.model_version, "note": result.note},
            )
        ctx.audit.record(
            ctx.run_id, EventType.DECISION, step=STEP, status="ok",
            message=(f"analyze: {counts['ok']} ok, {counts['partial']} partial, "
                     f"{counts['failed']} to retry"),
            metadata=counts,
        )

    return {RunState.ANALYZE: analyze}
