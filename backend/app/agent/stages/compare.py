"""COMPARE stage: relate each new paper's claims to the claims already in the library.

Why this shape (mirrors stages/claims.py):
- Work list = ACTIVE papers at stage CLAIMS_DONE, oldest first, capped at the
  paper budget. Moving a paper to COMPARE_DONE makes a re-run idempotent.
- "Library" = claims of OTHER papers in the same mission. Pairs already stored
  (in either direction) are skipped, so two new papers in one run are not compared
  twice and a retry never duplicates a relation.
- Stored as (claim_id_a = library claim, claim_id_b = new claim): "B relates to A".
  Every row is POTENTIAL with its confidence (rule 5); nothing here promotes it.
- Per paper, the relations found and the stage move are ONE transaction. If any
  pair could not be classified (model down, reply invalid twice) the relations that
  worked are still saved but the paper stays at CLAIMS_DONE, an error is counted
  and audited, and the next run retries only the missing pairs. Nothing is silent.
- A paper with no candidates (empty library, nothing similar) still advances: an
  honest empty result, otherwise it would be re-examined every run.
- Model calls run in a worker thread so the kill switch stays live. GateBlocked
  always propagates. Audit messages carry ids and counts only, never claim text.
"""

import asyncio
import logging

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.agent.audit import EventType
from app.agent.orchestrator import StageContext, StageFn
from app.agent.safety_gate import GateBlocked
from app.agent.state import RunState
from app.claims.comparison import (
    ClaimView, PairStatus, PairVerdict, classify_pair, find_candidates,
)
from app.config import Settings
from app.db.models import Claim, ClaimRelation, Evidence, Paper, ResearchRun
from app.llm.router import LLMRouter

logger = logging.getLogger(__name__)

STEP = "COMPARE"
CLAIMS_DONE = "CLAIMS_DONE"
COMPARE_DONE = "COMPARE_DONE"
MAX_PAIRS_PER_PAPER = 10  # model calls per paper; the run-level LLM budget still applies


def _views(session: Session, claims: list[Claim]) -> list[ClaimView]:
    """Build ClaimViews, attaching only excerpts our verifier matched (rule 4)."""
    ids = [c.id for c in claims]
    verified: dict[int, list[str]] = {}
    if ids:
        rows = session.execute(
            select(Evidence.claim_id, Evidence.excerpt)
            .where(Evidence.claim_id.in_(ids), Evidence.verification_status == "VERIFIED")
            .order_by(Evidence.id)
        ).all()
        for claim_id, excerpt in rows:
            verified.setdefault(claim_id, []).append(excerpt)
    return [ClaimView(c.id, c.paper_id, c.claim_text, c.dataset, c.methodology, c.metric,
                      tuple(verified.get(c.id, ()))) for c in claims]


def _load_papers(ctx: StageContext, limit: int) -> list[tuple[int, str]]:
    with ctx.session_factory() as session:
        rows = session.execute(
            select(Paper.id, Paper.external_id)
            .where(Paper.status == "ACTIVE", Paper.stage == CLAIMS_DONE)
            .order_by(Paper.id).limit(limit)
        ).all()
    return [(r.id, r.external_id) for r in rows]


def _load_inputs(
    ctx: StageContext, paper_id: int
) -> tuple[list[ClaimView], list[ClaimView], set[frozenset[int]]]:
    """New claims, library claims, and the pairs already related (order ignored)."""
    with ctx.session_factory() as session:
        mission_id = session.scalar(
            select(Claim.mission_id).where(Claim.paper_id == paper_id).limit(1))
        new = list(session.scalars(select(Claim).where(Claim.paper_id == paper_id)
                                   .order_by(Claim.id)))
        if mission_id is None or not new:
            return [], [], set()
        library = list(session.scalars(
            select(Claim).where(Claim.mission_id == mission_id, Claim.paper_id != paper_id)
            .order_by(Claim.id)))
        new_ids = {c.id for c in new}
        pairs = {frozenset((r.claim_id_a, r.claim_id_b)) for r in session.scalars(
            select(ClaimRelation).where(ClaimRelation.claim_id_a.in_(new_ids)
                                        | ClaimRelation.claim_id_b.in_(new_ids)))}
        return _views(session, new), _views(session, library), pairs


def _save(ctx: StageContext, paper_id: int,
          found: list[tuple[int, int, PairVerdict]], advance: bool) -> bool:
    """Insert relations; move the stage only when `advance`. False = lost a race."""
    with ctx.session_factory() as session:
        if advance:
            moved = session.execute(
                update(Paper).where(Paper.id == paper_id, Paper.stage == CLAIMS_DONE)
                .values(stage=COMPARE_DONE))
            if moved.rowcount != 1:
                session.rollback()
                return False
        for library_id, new_id, v in found:
            session.add(ClaimRelation(
                claim_id_a=library_id, claim_id_b=new_id, relation_type=v.relation,
                explanation=v.explanation or None, confidence=v.confidence,
                verification_status="POTENTIAL"))
        session.commit()
    return True


def _count_error(ctx: StageContext, paper_id: int, external_id: str, why: str) -> None:
    with ctx.session_factory() as session:
        session.execute(update(ResearchRun).where(ResearchRun.id == ctx.run_id)
                        .values(errors=ResearchRun.errors + 1))
        session.commit()
    ctx.audit.record(
        ctx.run_id, EventType.ERROR, step=STEP, status="error",
        message=f"paper {paper_id}: comparison incomplete, will retry next run: {why}",
        metadata={"paper_id": paper_id, "external_id": external_id},
    )


def _classify_all(router: LLMRouter, run_id: int, cands: list) -> list[PairVerdict]:
    return [classify_pair(router, run_id, new=c.new, library=c.library) for c in cands]


def make_compare_stage(router: LLMRouter, settings: Settings) -> dict[RunState, StageFn]:
    async def compare(ctx: StageContext) -> None:
        totals = {"papers": 0, "pairs": 0, "relations": 0, "downgraded": 0, "failed_pairs": 0}
        for paper_id, external_id in _load_papers(ctx, settings.max_papers_per_run):
            try:
                new, library, existing = _load_inputs(ctx, paper_id)
                cands = [c for c in find_candidates(new, library, max_pairs=MAX_PAIRS_PER_PAPER * 2)
                         if frozenset((c.new.claim_id, c.library.claim_id)) not in existing]
                cands = cands[:MAX_PAIRS_PER_PAPER]
                verdicts = await asyncio.to_thread(_classify_all, router, ctx.run_id, cands)
            except GateBlocked:
                raise
            except Exception as exc:  # one bad paper must not end the run (rule 3)
                logger.exception("comparing paper %s failed", paper_id)
                _count_error(ctx, paper_id, external_id, f"unexpected {type(exc).__name__}")
                continue
            found = [(c.library.claim_id, c.new.claim_id, v)
                     for c, v in zip(cands, verdicts) if v.status is PairStatus.RELATED]
            failed = sum(v.status is PairStatus.FAILED for v in verdicts)
            try:
                saved = _save(ctx, paper_id, found, advance=failed == 0)
            except Exception as exc:
                logger.exception("saving relations for paper %s failed", paper_id)
                _count_error(ctx, paper_id, external_id, f"could not save ({type(exc).__name__})")
                continue
            if not saved:
                continue
            downgraded = sum(v.downgraded for _, _, v in found)
            totals["pairs"] += len(cands)
            totals["relations"] += len(found)
            totals["downgraded"] += downgraded
            totals["failed_pairs"] += failed
            if failed:
                _count_error(ctx, paper_id, external_id, f"{failed} of {len(cands)} pairs failed")
            else:
                totals["papers"] += 1
            ctx.audit.record(
                ctx.run_id, EventType.DECISION, step=STEP,
                status="ok" if not failed else "partial",
                message=(f"paper {paper_id}: {len(cands)} pairs compared, {len(found)} "
                         f"relations ({downgraded} downgraded), {failed} failed"),
                metadata={"paper_id": paper_id, "external_id": external_id, "pairs": len(cands),
                          "relations": len(found), "downgraded": downgraded, "failed": failed},
            )
        ctx.audit.record(
            ctx.run_id, EventType.DECISION, step=STEP, status="ok",
            message=(f"compare: {totals['papers']} papers done, {totals['relations']} "
                     f"potential relations, {totals['failed_pairs']} pairs to retry"),
            metadata=totals,
        )

    return {RunState.COMPARE: compare}
