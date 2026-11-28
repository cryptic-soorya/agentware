"""CLAIMS stage: extract claims with verified evidence from analysed papers.

Why this shape (mirrors stages/analyze.py):
- Work list = ACTIVE papers at stage ANALYZED, oldest first, capped at the paper
  budget. Moving a paper to CLAIMS_DONE makes a re-run idempotent. A paper with
  zero claims still moves on (an honest empty result), otherwise it would be
  re-asked every run.
- Claims, evidence rows and the stage change are ONE transaction, guarded by
  `WHERE stage = ANALYZED`; if it matches nothing, someone else handled the paper
  and nothing is written (no duplicate claims).
- Text source: the saved `.txt` beside the PDF when the analysis was not
  abstract-only and the file is readable; otherwise the abstract. Evidence from
  the abstract is marked `section = "abstract"` since the Evidence table has no
  source column.
- Evidence status is the verifier's verdict only (rule 4). Unmatched stays
  UNVERIFIED and is stored, never hidden.
- FAILED papers stay put, count an error and are audited; PARTIAL is the designed
  fallback, not an error. GateBlocked always propagates. Audit messages carry ids
  and counts only, never paper or model text.
- Model call and file read run in a worker thread so the kill switch stays live.

Wiring: this is a plain StageFn, not a {RunState: fn} dict, because RunState has
no CLAIMS state yet. See the hand-off notes for how compose.py should call it.
"""

import asyncio
import logging
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select, update

from app.agent.audit import EventType
from app.agent.orchestrator import StageContext, StageFn
from app.agent.safety_gate import GateBlocked
from app.agent.stages.fulltext import text_path_for
from app.claims.evidence import Source, VerificationStatus
from app.claims.extraction import ExtractionResult, ExtractionStatus, extract_claims
from app.config import Settings
from app.db.models import Claim, Evidence, Mission, Paper, PaperAnalysis, ResearchRun
from app.llm.router import LLMRouter

logger = logging.getLogger(__name__)

STEP = "CLAIMS"
ANALYZED = "ANALYZED"
CLAIMS_DONE = "CLAIMS_DONE"


@dataclass(frozen=True)
class _Work:
    paper_id: int
    external_id: str
    title: str
    abstract: str | None
    local_path: str | None
    abstract_only: bool


def _load_context(ctx: StageContext) -> tuple[int, str]:
    with ctx.session_factory() as session:
        run = session.get(ResearchRun, ctx.run_id)
        return run.mission_id, session.get(Mission, run.mission_id).research_question


def _load_work(ctx: StageContext, limit: int) -> list[_Work]:
    with ctx.session_factory() as session:
        rows = session.execute(
            select(Paper.id, Paper.external_id, Paper.title, Paper.abstract, Paper.local_path,
                   PaperAnalysis.abstract_only)
            .join(PaperAnalysis, PaperAnalysis.paper_id == Paper.id, isouter=True)
            .where(Paper.status == "ACTIVE", Paper.stage == ANALYZED)
            .order_by(Paper.id)
            .limit(limit)
        ).all()
    # No analysis row should not happen; treat it as abstract-only (the safe side).
    return [_Work(r.id, r.external_id, r.title, r.abstract, r.local_path,
                  True if r.abstract_only is None else r.abstract_only) for r in rows]


def _read_text(work: _Work) -> str | None:
    if work.abstract_only or not work.local_path:
        return None
    try:
        return text_path_for(Path(work.local_path)).read_text(encoding="utf-8")
    except OSError:
        return None  # unreadable: fall back to the abstract


def _extract(router: LLMRouter, run_id: int, question: str, work: _Work) -> ExtractionResult:
    return extract_claims(router, run_id, research_question=question, title=work.title,
                          abstract=work.abstract, full_text=_read_text(work))


def _save(ctx: StageContext, mission_id: int, work: _Work, result: ExtractionResult) -> bool:
    with ctx.session_factory() as session:
        moved = session.execute(
            update(Paper).where(Paper.id == work.paper_id, Paper.stage == ANALYZED)
            .values(stage=CLAIMS_DONE)
        )
        if moved.rowcount != 1:
            session.rollback()
            return False
        for ec in result.claims:
            c = ec.claim
            row = Claim(paper_id=work.paper_id, mission_id=mission_id, claim_text=c.text,
                        claim_type=c.type, confidence=c.confidence, dataset=c.dataset,
                        methodology=c.methodology, metric=c.metric)
            session.add(row)
            session.flush()  # need row.id for the evidence rows
            for ev in ec.evidence:
                session.add(Evidence(
                    claim_id=row.id, paper_id=work.paper_id, excerpt=ev.excerpt,
                    section="abstract" if ev.source is Source.ABSTRACT else None,
                    verification_status=ev.status.value,
                ))
        session.commit()
    return True


def _audit_failure(ctx: StageContext, work: _Work, why: str) -> None:
    with ctx.session_factory() as session:
        session.execute(update(ResearchRun).where(ResearchRun.id == ctx.run_id)
                        .values(errors=ResearchRun.errors + 1))
        session.commit()
    ctx.audit.record(
        ctx.run_id, EventType.ERROR, step=STEP, status="error",
        message=f"paper {work.paper_id} left without claims, will retry next run: {why}",
        metadata={"paper_id": work.paper_id, "external_id": work.external_id},
    )


def make_claims_stage(router: LLMRouter, settings: Settings) -> StageFn:
    async def claims(ctx: StageContext) -> None:
        mission_id, question = _load_context(ctx)
        counts = {"ok": 0, "partial": 0, "failed": 0}
        for work in _load_work(ctx, settings.max_papers_per_run):
            try:
                result = await asyncio.to_thread(_extract, router, ctx.run_id, question, work)
            except GateBlocked:
                raise
            except Exception as exc:  # one bad paper must not end the run (rule 3)
                logger.exception("extracting claims for paper %s failed", work.paper_id)
                _audit_failure(ctx, work, f"unexpected {type(exc).__name__}")
                counts["failed"] += 1
                continue
            if result.status is ExtractionStatus.FAILED:
                _audit_failure(ctx, work, result.note)
                counts["failed"] += 1
                continue
            try:
                saved = _save(ctx, mission_id, work, result)
            except Exception as exc:
                logger.exception("saving claims for paper %s failed", work.paper_id)
                _audit_failure(ctx, work, f"could not save ({type(exc).__name__})")
                counts["failed"] += 1
                continue
            if not saved:
                continue
            counts[result.status.value.lower()] += 1
            verified = sum(e.status is VerificationStatus.VERIFIED
                           for c in result.claims for e in c.evidence)
            total = sum(len(c.evidence) for c in result.claims)
            ctx.audit.record(
                ctx.run_id, EventType.DECISION, step=STEP,
                status="ok" if result.status is ExtractionStatus.OK else "partial",
                message=f"paper {work.paper_id}: {len(result.claims)} claims, "
                        f"{verified}/{total} excerpts verified ({result.status.value})",
                metadata={"paper_id": work.paper_id, "external_id": work.external_id,
                          "status": result.status.value, "claims": len(result.claims),
                          "excerpts_verified": verified, "excerpts_total": total,
                          "evidence_source": result.source.value,
                          "text_truncated": result.text_truncated,
                          "model_version": result.model_version, "note": result.note},
            )
        ctx.audit.record(
            ctx.run_id, EventType.DECISION, step=STEP, status="ok",
            message=(f"claims: {counts['ok']} ok, {counts['partial']} partial, "
                     f"{counts['failed']} to retry"),
            metadata=counts,
        )

    return claims
