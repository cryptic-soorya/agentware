"""Startup sweep: close runs that were left unfinished by a dead process.

Why: a run only lives while its asyncio task lives. If the backend restarts
mid-run, the task is gone but the DB row still says "running", so the UI shows
a phantom run forever and the Stop button aims at it. On startup nothing can
legitimately be running yet (this process has launched nothing), so every
non-terminal run is an orphan.

The sweep goes through `transition()`, so it obeys the same state rules and
writes the same audit events as any other ending (rules 7 and 11).
"""

import logging

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.agent.audit import AuditError, AuditService, EventType
from app.agent.state import TERMINAL_STATUSES, InvalidTransition, RunState, transition
from app.db.models import ResearchRun

logger = logging.getLogger(__name__)

REASON = "interrupted by backend restart"


def sweep_orphaned_runs(session_factory: sessionmaker[Session], audit: AuditService) -> list[int]:
    """Mark every unfinished run FAILED. Returns the ids it closed.

    FAILED, not PARTIAL: an interrupted run never produced its brief, so it
    should not look like a run that ended on its own terms. Idempotent: a
    second call finds nothing left to close.
    """
    with session_factory() as session:
        ids = list(session.scalars(
            select(ResearchRun.id).where(ResearchRun.status.not_in(TERMINAL_STATUSES))
        ))
    closed: list[int] = []
    for run_id in ids:
        try:
            transition(session_factory, audit, run_id, RunState.FAILED, REASON)
            audit.record(run_id, EventType.ERROR, message=REASON, status="error")
            closed.append(run_id)
        except (InvalidTransition, AuditError) as exc:
            logger.error("could not close orphaned run %s: %s", run_id, exc)
    return closed
