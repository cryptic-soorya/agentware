"""EVALUATE stage: decide which stored papers are relevant to the mission.

Why this shape:
- Papers carry no run or mission link in the schema, so the work list is "every
  ACTIVE paper still at stage DISCOVERED", oldest first, capped at the paper
  budget. That makes a re-run idempotent (decided papers are skipped) and gives
  papers the model could not judge a retry. Limit: with several missions, a
  paper would be judged against whichever mission runs first.
- Each decision is committed the moment it is made, so a stop or crash keeps
  the work done so far and a re-run resumes where it left off.
- One bad paper never ends the run (rule 3): its failure is audited, counted,
  and the paper stays undecided. GateBlocked is the exception: a block is the
  orchestrator's decision, so it is re-raised untouched.
- The model call runs in a worker thread so a slow model cannot freeze the
  event loop and, with it, the kill switch (same reason as discovery.py).
- The model's reason is saved on the paper and in audit METADATA only. Audit
  messages stay free of external-derived text.
"""

import asyncio
import logging
from dataclasses import dataclass

from sqlalchemy import select, update

from app.agent.audit import EventType
from app.agent.orchestrator import StageContext, StageFn
from app.agent.safety_gate import GateBlocked
from app.agent.state import RunState
from app.analysis.relevance import Decision, RelevanceResult, assess_relevance
from app.config import Settings
from app.db.models import Mission, Paper, ResearchRun
from app.llm.router import LLMRouter

logger = logging.getLogger(__name__)

STEP = "EVALUATE"
UNDECIDED_STAGE = "DISCOVERED"  # the default stage dedup gives a new paper
DECIDED_STAGE = "EVALUATED"


@dataclass(frozen=True)
class _Work:
    """Plain values copied out of the database so no ORM object crosses a thread."""

    paper_id: int
    external_id: str
    title: str
    abstract: str | None


@dataclass(frozen=True)
class _MissionInfo:
    research_question: str
    keywords: list[str]
    threshold: float


def _load_mission(ctx: StageContext) -> _MissionInfo:
    with ctx.session_factory() as session:
        mission = session.get(Mission, session.get(ResearchRun, ctx.run_id).mission_id)
        return _MissionInfo(
            mission.research_question, list(mission.keywords or []), mission.relevance_threshold
        )


def _load_work(ctx: StageContext, limit: int) -> list[_Work]:
    with ctx.session_factory() as session:
        rows = session.execute(
            select(Paper.id, Paper.external_id, Paper.title, Paper.abstract)
            .where(Paper.status == "ACTIVE", Paper.stage == UNDECIDED_STAGE)
            .order_by(Paper.id)
            .limit(limit)
        ).all()
    return [_Work(r.id, r.external_id, r.title, r.abstract) for r in rows]


def _save(ctx: StageContext, paper_id: int, result: RelevanceResult) -> bool:
    """Write the decision. The WHERE on stage means a paper decided elsewhere in
    the meantime is not overwritten; False means nothing was written."""
    status = "ACTIVE" if result.decision is Decision.KEEP else "DISCARDED"
    with ctx.session_factory() as session:
        done = session.execute(
            update(Paper)
            .where(Paper.id == paper_id, Paper.stage == UNDECIDED_STAGE)
            .values(relevance_score=result.score, decision_reason=result.reason,
                    status=status, stage=DECIDED_STAGE)
        )
        session.commit()
    return done.rowcount == 1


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
        message=f"paper {work.paper_id} left undecided: {why}",
        metadata={"paper_id": work.paper_id, "external_id": work.external_id},
    )


def make_evaluate_stage(router: LLMRouter, settings: Settings) -> dict[RunState, StageFn]:
    async def evaluate(ctx: StageContext) -> None:
        mission = _load_mission(ctx)
        counts = {Decision.KEEP: 0, Decision.DISCARD: 0, Decision.UNSCORED: 0}
        for work in _load_work(ctx, settings.max_papers_per_run):
            # GateBlocked (stop flag, paper cap) propagates to the orchestrator.
            ctx.gate.authorize_paper(ctx.run_id)
            try:
                result = await asyncio.to_thread(
                    assess_relevance, router, ctx.run_id,
                    research_question=mission.research_question, keywords=mission.keywords,
                    threshold=mission.threshold, title=work.title, abstract=work.abstract,
                )
            except GateBlocked:
                raise
            except Exception as exc:  # one bad paper must not end the run (rule 3)
                logger.exception("evaluating paper %s failed", work.paper_id)
                _audit_failure(ctx, work, f"unexpected {type(exc).__name__}")
                counts[Decision.UNSCORED] += 1
                continue
            counts[result.decision] += 1
            if result.decision is Decision.UNSCORED:
                _audit_failure(ctx, work, result.reason)  # stays undecided, retried next run
                continue
            if not _save(ctx, work.paper_id, result):
                continue  # decided elsewhere meanwhile; nothing to record
            ctx.audit.record(
                ctx.run_id, EventType.DECISION, step=STEP, status="ok",
                message=f"paper {work.paper_id} {result.decision.value}",
                metadata={"paper_id": work.paper_id, "external_id": work.external_id,
                          "decision": result.decision.value, "score": result.score,
                          "source": result.source.value, "reason": result.reason},
            )
        ctx.audit.record(
            ctx.run_id, EventType.DECISION, step=STEP, status="ok",
            message=(f"evaluated {sum(counts.values())}: {counts[Decision.KEEP]} kept, "
                     f"{counts[Decision.DISCARD]} discarded, {counts[Decision.UNSCORED]} unscored"),
            metadata={k.value.lower(): v for k, v in counts.items()},
        )

    return {RunState.EVALUATE: evaluate}
