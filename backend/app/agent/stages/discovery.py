"""DISCOVER, NORMALIZE and DEDUPLICATE stages, wired to the arXiv adapter.

Why a factory: the three stages share one thing (the papers found this run),
and the orchestrator's stage signature has no place to carry it. A closure
keeps that hand-off private to these stages and keyed by run id, so two runs
never mix their papers.

Why the fetch runs in a worker thread: the adapter is synchronous (httpx plus
sleeps between retries). Calling it directly would freeze the event loop, and
with it the kill switch. The thread itself cannot be cancelled mid-request
(known limit, see progress.md), but the request has a timeout and the gate
blocks the next call.

Failure policy: a source failure (timeout, HTTP error, bad feed, oversize)
is audited and counted as a run error, then the run carries on with zero
papers and ends PARTIAL. A GateBlocked is never caught here: the orchestrator
owns what a block means.
"""

import asyncio
import time

from sqlalchemy import update

from app.agent.audit import EventType
from app.agent.orchestrator import StageContext, StageFn
from app.agent.state import RunState
from app.config import Settings
from app.db.models import Mission, ResearchRun
from app.sources.arxiv import MAX_PAGE_SIZE, TOOL_NAME, ArxivClient, ArxivError
from app.sources.dedup import store_new_papers
from app.sources.schema import NormalizedPaper


def build_query(keywords: list[str]) -> str:
    """OR the mission keywords as quoted phrases. Quotes inside a keyword are
    dropped so a keyword cannot break out of its phrase."""
    phrases = [k.replace('"', " ").strip() for k in keywords]
    return " OR ".join(f'all:"{p}"' for p in phrases if p)


def _count_error(ctx: StageContext) -> None:
    with ctx.session_factory() as session:
        session.execute(
            update(ResearchRun).where(ResearchRun.id == ctx.run_id)
            .values(errors=ResearchRun.errors + 1)
        )
        session.commit()


def _set_papers_found(ctx: StageContext, count: int) -> None:
    with ctx.session_factory() as session:
        session.execute(
            update(ResearchRun).where(ResearchRun.id == ctx.run_id)
            .values(papers_found=count)
        )
        session.commit()


def make_discovery_stages(client: ArxivClient, settings: Settings) -> dict[RunState, StageFn]:
    found: dict[int, list[NormalizedPaper]] = {}

    async def discover(ctx: StageContext) -> None:
        with ctx.session_factory() as session:
            mission_id = session.get(ResearchRun, ctx.run_id).mission_id
            keywords = list(session.get(Mission, mission_id).keywords or [])
        query = build_query(keywords)
        found[ctx.run_id] = []
        if not query:
            _count_error(ctx)
            ctx.audit.record(ctx.run_id, EventType.ERROR, step="DISCOVER",
                             message="mission has no keywords; nothing to search", status="error")
            return
        max_results = min(settings.max_papers_per_run, MAX_PAGE_SIZE)
        started = time.monotonic()
        try:
            result = await asyncio.to_thread(client.search, ctx.run_id, query, 0, max_results)
        except ArxivError as exc:
            _count_error(ctx)
            ctx.audit.record(ctx.run_id, EventType.ERROR, step="DISCOVER", tool_name=TOOL_NAME,
                             message=f"source failure: {type(exc).__name__}: {exc}",
                             status="error")
            return
        found[ctx.run_id] = result.papers
        ctx.audit.record(
            ctx.run_id, EventType.TOOL_CALL, step="DISCOVER", tool_name=TOOL_NAME,
            message=f"parsed {len(result.papers)} papers, skipped {result.skipped} malformed",
            status="ok", duration_ms=int((time.monotonic() - started) * 1000),
            metadata={"parsed": len(result.papers), "skipped": result.skipped,
                      "max_results": max_results},
        )

    async def normalize(ctx: StageContext) -> None:
        # The adapter already normalized each entry while parsing (whitespace,
        # id without version, dates), so nothing is left to transform. This
        # stage records the count honestly instead of pretending to do work.
        papers = found.get(ctx.run_id, [])
        _set_papers_found(ctx, len(papers))
        ctx.audit.record(ctx.run_id, EventType.DECISION, step="NORMALIZE",
                         message=f"{len(papers)} normalized papers carried forward", status="ok")

    async def deduplicate(ctx: StageContext) -> None:
        papers = found.pop(ctx.run_id, [])
        with ctx.session_factory() as session:
            mission_id = session.get(ResearchRun, ctx.run_id).mission_id
            result = store_new_papers(session, papers, mission_id)
        ctx.audit.record(
            ctx.run_id, EventType.DECISION, step="DEDUPLICATE", status="ok",
            message=f"{result.new} new, {result.duplicates} already stored",
            metadata={"new": result.new, "duplicates": result.duplicates},
        )

    return {RunState.DISCOVER: discover, RunState.NORMALIZE: normalize,
            RunState.DEDUPLICATE: deduplicate}
