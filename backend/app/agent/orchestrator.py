"""Orchestrator: one deterministic pipeline, stages injected as functions.

Why stages are injected: today every stage is a stub, so this file can be
finished, tested and trusted before any real tool exists. Later tasks plug in
real stages without touching the control flow. The orchestrator never knows
source details (CLAUDE.md): it only runs stages.

Control-flow rules, the "why":
- The gate is consulted between stages, so a stop or a budget limit is noticed
  at the next stage boundary even if a stage makes no gated call.
- A stop (or finished run) is not an error: the kill switch already owns the
  final state, so we simply return without touching it.
- Budget refusals end the run as PARTIAL (results so far are kept). Any other
  unexpected failure ends it as FAILED, with an audit event. Nothing is silent.
- Per-paper failures must be handled INSIDE stages so one bad paper never gets
  here (rule 3); this layer only catches what escapes a whole stage.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from sqlalchemy import update
from sqlalchemy.orm import Session, sessionmaker

from app.agent.audit import AuditError, AuditService, EventType
from app.agent.kill_switch import KillSwitch
from app.agent.safety_gate import BlockCode, GateBlocked, SafetyGate
from app.agent.state import PIPELINE, InvalidTransition, RunState, transition
from app.db.models import ResearchRun

logger = logging.getLogger(__name__)

# A block that just means "the run is over or was stopped": not an error.
_QUIET_CODES = {BlockCode.STOPPED, BlockCode.RUN_NOT_ACTIVE}
# A block that means "we hit a limit": end early, keep partial results.
_BUDGET_CODES = {
    BlockCode.DURATION_EXCEEDED, BlockCode.BUDGET_LLM_CALLS, BlockCode.BUDGET_TOKENS,
    BlockCode.BUDGET_PAPERS,
    # Source kept failing: the retry cap is a limit we hit, not a policy breach,
    # so keep what we have (plan s9: mark source failed, continue).
    BlockCode.RETRIES_EXCEEDED,
}


@dataclass
class StageContext:
    run_id: int
    gate: SafetyGate
    audit: AuditService
    session_factory: sessionmaker[Session]


StageFn = Callable[[StageContext], Awaitable[None]]


async def stub_stage(ctx: StageContext) -> None:
    """Placeholder stage. Does nothing; the transition itself is audited."""


@dataclass
class Orchestrator:
    session_factory: sessionmaker[Session]
    gate: SafetyGate
    audit: AuditService
    kill_switch: KillSwitch
    stages: dict[RunState, StageFn] = field(default_factory=dict)

    def __post_init__(self) -> None:
        # Fill any stage not supplied with a stub, so the pipeline is always complete.
        self.stages = {s: self.stages.get(s, stub_stage) for s in PIPELINE}

    def launch(self, mission_id: int, trigger: str = "MANUAL") -> int:
        """Create a run and start it as a tracked task. Call from a running event loop."""
        with self.session_factory() as session:
            run = ResearchRun(mission_id=mission_id, trigger_type=trigger)
            session.add(run)
            session.commit()
            run_id = run.id
        task = asyncio.create_task(self.run(run_id), name=f"run-{run_id}")
        self.kill_switch.track(run_id, task)  # so the kill switch can cancel it
        return run_id

    async def run(self, run_id: int) -> None:
        ctx = StageContext(run_id, self.gate, self.audit, self.session_factory)
        self._audit(run_id, EventType.RUN_STARTED, "run started", "ok")
        try:
            for state in PIPELINE:
                self.gate.check_run_active(run_id)
                transition(self.session_factory, self.audit, run_id, state)
                await self.stages[state](ctx)
            self._finish(run_id)
        except InvalidTransition as exc:
            # Someone else (the kill switch) moved the run to a terminal state.
            logger.info("run %s ended elsewhere: %s", run_id, exc)
        except GateBlocked as exc:
            self._handle_block(run_id, exc)
        except Exception as exc:  # a whole stage failed: record it, end the run
            self._handle_failure(run_id, exc)
        # asyncio.CancelledError is deliberately NOT caught: the kill switch
        # owns the final state and awaits this task's cancellation.

    # ---------- endings ----------

    def _finish(self, run_id: int) -> None:
        with self.session_factory() as session:
            errors = session.get(ResearchRun, run_id).errors
        outcome = RunState.COMPLETE if errors == 0 else RunState.PARTIAL
        transition(self.session_factory, self.audit, run_id, outcome)
        self._audit(run_id, EventType.RUN_COMPLETED, f"finished as {outcome.value}", "ok")

    def _handle_block(self, run_id: int, exc: GateBlocked) -> None:
        if exc.code in _QUIET_CODES:
            return  # stopped or already finished; nothing more to do
        end_state = RunState.PARTIAL if exc.code in _BUDGET_CODES else RunState.FAILED
        if exc.code is BlockCode.RETRIES_EXCEEDED:
            self._count_error(run_id)  # a failed source is an error, like a timeout
        self._end_with(run_id, end_state, f"gate blocked the run: {exc}")

    def _handle_failure(self, run_id: int, exc: Exception) -> None:
        self._count_error(run_id)
        self._audit(run_id, EventType.ERROR, f"stage failed: {type(exc).__name__}: {exc}", "error")
        self._end_with(run_id, RunState.FAILED, "unexpected stage failure")

    def _end_with(self, run_id: int, state: RunState, message: str) -> None:
        try:
            transition(self.session_factory, self.audit, run_id, state, message)
        except InvalidTransition:
            pass  # a stop won the race; its state stands
        except AuditError:
            logger.error("could not audit end state %s for run %s", state.value, run_id)

    # ---------- small helpers ----------

    def _count_error(self, run_id: int) -> None:
        with self.session_factory() as session:
            session.execute(
                update(ResearchRun).where(ResearchRun.id == run_id)
                .values(errors=ResearchRun.errors + 1)
            )
            session.commit()

    def _audit(self, run_id: int, event: EventType, message: str, status: str) -> None:
        try:
            self.audit.record(run_id, event, message=message, status=status)
        except AuditError:
            logger.error("audit write failed for %s on run %s", event.value, run_id)
