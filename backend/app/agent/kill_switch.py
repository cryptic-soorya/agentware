"""Kill switch (CLAUDE.md rule 7).

stop() order, and why:
  1. Set the DB stop flag FIRST. From this moment the gate refuses every new
     tool and LLM call, even from a task that has not yet noticed the cancel.
  2. Audit STOP_REQUESTED.
  3. Cancel the run's tracked asyncio tasks and wait (bounded) for them.
  4. Mark the run STOPPED.
  5. Audit RUN_STOPPED with the measured latency.

Unlike the gate, the kill switch fails TOWARD stopping: if the audit store is
broken it logs the failure and still stops the run. A kill switch that refuses
to kill because logging failed would be worse than no logging.

Known limit: a blocking call already running inside a worker thread cannot be
interrupted by cancel(). The flag guarantees the NEXT call is refused, and the
download/LLM tools use timeouts so such a call is short-lived.
"""

import asyncio
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone

from sqlalchemy import update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.agent.audit import AuditError, AuditService, EventType
from app.agent.state import TERMINAL_STATUSES
from app.db.models import ResearchRun

logger = logging.getLogger(__name__)

CANCEL_WAIT_SECONDS = 5.0


@dataclass
class StopResult:
    run_id: int
    already_stopped: bool
    latency_ms: int
    cancelled_tasks: int
    stuck_tasks: int  # tasks that ignored cancellation within the wait


class RunNotFound(Exception):
    pass


@dataclass
class KillSwitch:
    session_factory: sessionmaker[Session]
    audit: AuditService
    cancel_wait_seconds: float = CANCEL_WAIT_SECONDS
    _tasks: dict[int, set[asyncio.Task]] = field(default_factory=dict)

    def track(self, run_id: int, task: asyncio.Task) -> None:
        """Register a task so stop() can cancel it. Auto-removes when it ends."""
        tasks = self._tasks.setdefault(run_id, set())
        tasks.add(task)
        task.add_done_callback(lambda t: tasks.discard(t))

    async def stop(self, run_id: int, reason: str = "kill switch") -> StopResult:
        started = time.perf_counter()

        if self._is_already_stopped(run_id):
            return StopResult(run_id, True, 0, 0, 0)

        db_error: SQLAlchemyError | None = None
        try:
            self._set_stop_flag(run_id, reason)  # step 1
        except SQLAlchemyError as exc:
            db_error = exc  # still cancel tasks below, then report
            logger.error("kill switch could not set stop flag for run %s: %s", run_id, exc)

        self._audit_safely(run_id, EventType.STOP_REQUESTED, reason, "requested")  # step 2

        cancelled, stuck = await self._cancel_tasks(run_id)  # step 3

        if db_error is None:
            self._mark_stopped(run_id)  # step 4
        latency_ms = int((time.perf_counter() - started) * 1000)
        self._audit_safely(  # step 5
            run_id, EventType.RUN_STOPPED, reason, "stopped",
            {"latency_ms": latency_ms, "cancelled_tasks": cancelled, "stuck_tasks": stuck},
        )
        if stuck:
            self._audit_safely(
                run_id, EventType.ERROR, f"{stuck} task(s) ignored cancellation", "error"
            )
        if db_error is not None:
            raise db_error  # tasks are cancelled, but the caller must know the DB write failed
        return StopResult(run_id, False, latency_ms, cancelled, stuck)

    # ---------- internals ----------

    def _is_already_stopped(self, run_id: int) -> bool:
        with self.session_factory() as s:
            run = s.get(ResearchRun, run_id)
            if run is None:
                raise RunNotFound(f"run {run_id} not found")
            # Any finished run counts: stopping a COMPLETE run must not rewrite
            # its history to STOPPED (terminal states are final).
            return run.status in TERMINAL_STATUSES

    def _set_stop_flag(self, run_id: int, reason: str) -> None:
        with self.session_factory() as s:
            s.execute(
                update(ResearchRun)
                .where(ResearchRun.id == run_id)
                .values(stop_requested=True, stopped_reason=reason)
            )
            s.commit()

    def _mark_stopped(self, run_id: int) -> None:
        with self.session_factory() as s:
            s.execute(
                update(ResearchRun)
                .where(ResearchRun.id == run_id)
                .values(status="STOPPED", finished_at=datetime.now(timezone.utc))
            )
            s.commit()

    async def _cancel_tasks(self, run_id: int) -> tuple[int, int]:
        current = asyncio.current_task()  # never await ourselves if called from a tracked task
        tasks = [t for t in self._tasks.get(run_id, set()) if t is not current and not t.done()]
        for t in tasks:
            t.cancel()
        if not tasks:
            return 0, 0
        _, pending = await asyncio.wait(tasks, timeout=self.cancel_wait_seconds)
        return len(tasks) - len(pending), len(pending)

    def _audit_safely(self, run_id, event, message, status, metadata=None) -> None:
        try:
            self.audit.record(run_id, event, message=message, status=status, metadata=metadata)
        except AuditError:
            logger.error("audit write failed while recording %s for run %s", event.value, run_id)
