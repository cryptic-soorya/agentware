"""RETRIEVE and EXTRACT stages: get each kept paper's full text, or fall back.

Why this shape:
- Stage flow per paper: EVALUATED -> RETRIEVED (PDF cached, `local_path` set)
  -> EXTRACTED (text saved beside the PDF). Same idempotency as evaluate.py:
  work lists select by stage, so a re-run skips finished papers and resumes.
- Two kinds of failure, handled differently on purpose:
  * PERMANENT (no PDF link, HTTP 404, not a PDF, over the size cap, encrypted,
    no text layer): retrying cannot help, and retrying every run would keep
    using a paper-cap slot. The paper moves to ABSTRACT_ONLY, so later stages
    analyse the abstract and mark the analysis lower confidence. This is the
    designed fallback, so it is audited but NOT counted in `errors` (otherwise
    most runs would end PARTIAL).
  * TRANSIENT (timeout, retries used up): the paper stays where it is, `errors`
    goes up and the event is audited. The next run tries again.
- GateBlocked normally propagates to the orchestrator (stop, budget, domain).
  Two codes are the exception because they describe ONE paper, not the run:
  PDF_TOO_LARGE and DOMAIN_NOT_ALLOWED (permanent) and RETRIES_EXCEEDED
  (transient). Treating those as
  run-ending would let a single bad PDF stop everything.
- Downloads and extraction run in worker threads so the event loop, and with it
  the kill switch, stays responsive (same reason as discovery.py).
- The extracted text is saved as `<pdf name>.txt` next to the PDF: no schema
  change, easy to inspect. ANALYZE must treat "stage == EXTRACTED" as "text
  file exists" and ABSTRACT_ONLY as "use the abstract".
- Audit messages carry ids and counts only; nothing taken from the PDF.
"""

import asyncio
import logging
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select, update

from app.agent.audit import EventType
from app.agent.orchestrator import StageContext, StageFn
from app.agent.safety_gate import BlockCode, GateBlocked
from app.agent.state import RunState
from app.config import Settings
from app.db.models import Paper, ResearchRun
from app.tools.pdf_download import PdfDownloader, PdfError, PdfTimeoutError
from app.tools.pdf_extract import PdfExtractError, PdfExtractor

logger = logging.getLogger(__name__)

IN_STAGE = "EVALUATED"
RETRIEVED = "RETRIEVED"
EXTRACTED = "EXTRACTED"
ABSTRACT_ONLY = "ABSTRACT_ONLY"

# GateBlocked codes that are about one paper rather than the whole run.
# DOMAIN_NOT_ALLOWED belongs here because `pdf_url` comes from an external feed:
# one hostile or odd link must be refused (the gate already audits the block)
# without being able to end every run.
_PAPER_PERMANENT = {BlockCode.PDF_TOO_LARGE, BlockCode.DOMAIN_NOT_ALLOWED}
_PAPER_TRANSIENT = {BlockCode.RETRIES_EXCEEDED}


def text_path_for(pdf_path: Path) -> Path:
    """Where a PDF's extracted text lives. One rule, used by writer and readers."""
    return pdf_path.with_suffix(".txt")


@dataclass(frozen=True)
class _Work:
    """Plain values copied out of the database so no ORM object crosses a thread."""

    paper_id: int
    external_id: str
    pdf_url: str | None
    local_path: str | None


def _load_work(ctx: StageContext, stage: str, limit: int) -> list[_Work]:
    with ctx.session_factory() as session:
        rows = session.execute(
            select(Paper.id, Paper.external_id, Paper.pdf_url, Paper.local_path)
            .where(Paper.status == "ACTIVE", Paper.stage == stage)
            .order_by(Paper.id)
            .limit(limit)
        ).all()
    return [_Work(r.id, r.external_id, r.pdf_url, r.local_path) for r in rows]


def _move(ctx: StageContext, paper_id: int, from_stage: str, to_stage: str,
          local_path: str | None = None) -> bool:
    """Advance a paper. The WHERE on stage means a paper moved elsewhere in the
    meantime is not overwritten; False means nothing was written."""
    values: dict[str, object] = {"stage": to_stage}
    if local_path is not None:
        values["local_path"] = local_path
    with ctx.session_factory() as session:
        done = session.execute(
            update(Paper).where(Paper.id == paper_id, Paper.stage == from_stage).values(**values)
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


def _audit_fallback(ctx: StageContext, step: str, work: _Work, why: str) -> None:
    ctx.audit.record(
        ctx.run_id, EventType.DECISION, step=step, status="fallback",
        message=f"paper {work.paper_id} moves to abstract-only: {why}",
        metadata={"paper_id": work.paper_id, "external_id": work.external_id, "reason": why},
    )


def _audit_transient(ctx: StageContext, step: str, work: _Work, why: str) -> None:
    _count_error(ctx)
    ctx.audit.record(
        ctx.run_id, EventType.ERROR, step=step, status="error",
        message=f"paper {work.paper_id} left in place, will retry next run: {why}",
        metadata={"paper_id": work.paper_id, "external_id": work.external_id},
    )


def _write_text(path: Path, text: str) -> None:
    tmp = path.with_suffix(".txt.part")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)  # atomic, so a crash never leaves a half-written text file


def make_fulltext_stages(
    downloader: PdfDownloader, extractor: PdfExtractor, settings: Settings
) -> dict[RunState, StageFn]:
    async def retrieve(ctx: StageContext) -> None:
        step = "RETRIEVE"
        counts = {"retrieved": 0, "abstract_only": 0, "retry_later": 0}
        for work in _load_work(ctx, IN_STAGE, settings.max_papers_per_run):
            try:
                result = await asyncio.to_thread(
                    downloader.download, ctx.run_id, work.external_id, work.pdf_url
                )
            except GateBlocked as blocked:
                if blocked.code in _PAPER_PERMANENT:
                    _move(ctx, work.paper_id, IN_STAGE, ABSTRACT_ONLY)
                    _audit_fallback(ctx, step, work, blocked.code.value)
                    counts["abstract_only"] += 1
                elif blocked.code in _PAPER_TRANSIENT:
                    _audit_transient(ctx, step, work, blocked.code.value)
                    counts["retry_later"] += 1
                else:
                    raise  # stop, budget, domain, duration: the orchestrator decides
                continue
            except PdfTimeoutError:
                _audit_transient(ctx, step, work, "timeout")
                counts["retry_later"] += 1
                continue
            except PdfError as exc:  # after PdfTimeoutError: everything else is permanent
                _move(ctx, work.paper_id, IN_STAGE, ABSTRACT_ONLY)
                _audit_fallback(ctx, step, work, type(exc).__name__)
                counts["abstract_only"] += 1
                continue
            except Exception as exc:  # one bad paper must not end the run (rule 3)
                logger.exception("retrieving paper %s failed", work.paper_id)
                _audit_transient(ctx, step, work, f"unexpected {type(exc).__name__}")
                counts["retry_later"] += 1
                continue
            if _move(ctx, work.paper_id, IN_STAGE, RETRIEVED, str(result.path)):
                counts["retrieved"] += 1
                ctx.audit.record(
                    ctx.run_id, EventType.DECISION, step=step, status="ok",
                    message=f"paper {work.paper_id} PDF retrieved",
                    metadata={"paper_id": work.paper_id, "external_id": work.external_id,
                              "size_bytes": result.size_bytes, "cached": result.cached},
                )
        ctx.audit.record(
            ctx.run_id, EventType.DECISION, step=step, status="ok",
            message=(f"retrieve: {counts['retrieved']} retrieved, {counts['abstract_only']} "
                     f"abstract-only, {counts['retry_later']} to retry"),
            metadata=counts,
        )

    async def extract(ctx: StageContext) -> None:
        step = "EXTRACT"
        counts = {"extracted": 0, "abstract_only": 0, "retry_later": 0}
        for work in _load_work(ctx, RETRIEVED, settings.max_papers_per_run):
            if not work.local_path:
                _move(ctx, work.paper_id, RETRIEVED, ABSTRACT_ONLY)
                _audit_fallback(ctx, step, work, "no local PDF path")
                counts["abstract_only"] += 1
                continue
            pdf_path = Path(work.local_path)
            try:
                result = await asyncio.to_thread(extractor.extract, ctx.run_id, pdf_path)
                await asyncio.to_thread(_write_text, text_path_for(pdf_path), result.text)
            except GateBlocked:
                raise  # stop or budget: the orchestrator decides
            except PdfExtractError as exc:
                _move(ctx, work.paper_id, RETRIEVED, ABSTRACT_ONLY)
                _audit_fallback(ctx, step, work, str(exc))
                counts["abstract_only"] += 1
                continue
            except Exception as exc:  # one bad paper must not end the run (rule 3)
                logger.exception("extracting paper %s failed", work.paper_id)
                _audit_transient(ctx, step, work, f"unexpected {type(exc).__name__}")
                counts["retry_later"] += 1
                continue
            if _move(ctx, work.paper_id, RETRIEVED, EXTRACTED):
                counts["extracted"] += 1
                ctx.audit.record(
                    ctx.run_id, EventType.DECISION, step=step, status="ok",
                    message=f"paper {work.paper_id} text extracted",
                    metadata={"paper_id": work.paper_id, "external_id": work.external_id,
                              "pages_total": result.pages_total, "pages_read": result.pages_read,
                              "pages_failed": result.pages_failed, "chars": result.chars,
                              "truncated": result.truncated},
                )
        ctx.audit.record(
            ctx.run_id, EventType.DECISION, step=step, status="ok",
            message=(f"extract: {counts['extracted']} extracted, {counts['abstract_only']} "
                     f"abstract-only, {counts['retry_later']} to retry"),
            metadata=counts,
        )

    return {RunState.RETRIEVE: retrieve, RunState.EXTRACT: extract}
