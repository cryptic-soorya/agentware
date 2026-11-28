"""SYNTHESIZE stage: write the run's reading brief and save it once.

Why this shape:
- One brief per run (`briefs.run_id` is unique). Idempotency: if a brief exists
  the stage does nothing; a concurrent double insert hits the unique constraint
  and is treated as "already done", not an error.
- The brief is always produced: model trouble falls back to a template inside
  the generator, so a failure here means something outside it broke (database).
  That is audited and counted in `errors`, and the stage returns instead of
  raising, so the run still finishes (PARTIAL) with its other results kept.
- Loading and the model call run in a worker thread so a slow model cannot
  freeze the event loop and the kill switch with it.
- GateBlocked is always re-raised. Audit messages carry ids and counts only.
"""

import asyncio
import logging

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from app.agent.audit import EventType
from app.agent.orchestrator import StageContext, StageFn
from app.agent.safety_gate import GateBlocked
from app.agent.state import RunState
from app.briefs.generator import BriefResult, build_brief, load_brief_input
from app.db.models import Brief, ResearchRun
from app.llm.router import LLMRouter

logger = logging.getLogger(__name__)

STEP = "BRIEF"


def _exists(ctx: StageContext) -> bool:
    with ctx.session_factory() as s:
        return s.scalar(select(Brief.id).where(Brief.run_id == ctx.run_id)) is not None


def _generate(router: LLMRouter, ctx: StageContext) -> tuple[int, BriefResult]:
    inp = load_brief_input(ctx.session_factory, ctx.run_id)
    return inp.mission_id, build_brief(router, ctx.run_id, inp)


def _save(ctx: StageContext, mission_id: int, result: BriefResult) -> bool:
    """False when another writer already saved this run's brief."""
    with ctx.session_factory() as s:
        s.add(Brief(mission_id=mission_id, run_id=ctx.run_id, content=result.content))
        try:
            s.commit()
        except IntegrityError:
            s.rollback()
            return False
    return True


def _fail(ctx: StageContext, why: str) -> None:
    with ctx.session_factory() as s:
        s.execute(update(ResearchRun).where(ResearchRun.id == ctx.run_id)
                  .values(errors=ResearchRun.errors + 1))
        s.commit()
    ctx.audit.record(ctx.run_id, EventType.ERROR, step=STEP, status="error",
                     message=f"brief not saved: {why}")


def make_brief_stage(router: LLMRouter) -> dict[RunState, StageFn]:
    async def brief(ctx: StageContext) -> None:
        if _exists(ctx):
            ctx.audit.record(ctx.run_id, EventType.DECISION, step=STEP, status="skipped",
                             message="brief already exists for this run")
            return
        try:
            mission_id, result = await asyncio.to_thread(_generate, router, ctx)
        except GateBlocked:
            raise
        except Exception as exc:
            logger.exception("generating brief for run %s failed", ctx.run_id)
            _fail(ctx, f"unexpected {type(exc).__name__}")
            return
        if not result.used_llm and result.paper_count:
            ctx.audit.record(ctx.run_id, EventType.DECISION, step=STEP, status="fallback",
                             message=f"brief written from template: {result.note}")
        try:
            saved = _save(ctx, mission_id, result)
        except Exception as exc:
            logger.exception("saving brief for run %s failed", ctx.run_id)
            _fail(ctx, f"could not save ({type(exc).__name__})")
            return
        message = (f"brief saved ({result.paper_count} papers, "
                   f"{'model' if result.used_llm else 'template'} prose)"
                   if saved else "brief already saved by another writer")
        ctx.audit.record(ctx.run_id, EventType.DECISION, step=STEP,
                         status="ok" if saved else "skipped", message=message,
                         metadata={"papers": result.paper_count, "used_llm": result.used_llm})

    return {RunState.SYNTHESIZE: brief}
