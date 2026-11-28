"""Run state machine (plan.md section 7).

Why a table plus compare-and-swap:
- The legal moves are data (ALLOWED_TRANSITIONS), so tests can check every
  legal and illegal move and a reviewer can read the whole flow at once.
- transition() updates with `WHERE status = <value just read>`. If something
  else (the kill switch) changed the status in between, zero rows update and we
  raise InvalidTransition. That is how a late COMPLETE can never overwrite a
  STOPPED: terminal states are final.
- Every change is audited as a STATE_TRANSITION (plan: each transition is an
  audit event).
"""

from datetime import datetime, timezone
from enum import Enum

from sqlalchemy import update
from sqlalchemy.orm import Session, sessionmaker

from app.agent.audit import AuditService, EventType
from app.db.models import ResearchRun


class RunState(str, Enum):
    IDLE = "IDLE"
    DISCOVER = "DISCOVER"
    NORMALIZE = "NORMALIZE"
    DEDUPLICATE = "DEDUPLICATE"
    EVALUATE = "EVALUATE"
    RETRIEVE = "RETRIEVE"
    EXTRACT = "EXTRACT"
    ANALYZE = "ANALYZE"
    CLAIMS = "CLAIMS"
    COMPARE = "COMPARE"
    SYNTHESIZE = "SYNTHESIZE"
    SAVE = "SAVE"
    DELIVER = "DELIVER"
    COMPLETE = "COMPLETE"
    RETRYING = "RETRYING"
    PARTIAL = "PARTIAL"  # ended early or with errors, results kept
    FAILED = "FAILED"
    STOPPED = "STOPPED"


# The happy path, in order. IDLE is the start, not a stage.
PIPELINE: tuple[RunState, ...] = (
    RunState.DISCOVER, RunState.NORMALIZE, RunState.DEDUPLICATE, RunState.EVALUATE,
    RunState.RETRIEVE, RunState.EXTRACT, RunState.ANALYZE, RunState.CLAIMS,
    RunState.COMPARE,
    RunState.SYNTHESIZE, RunState.SAVE, RunState.DELIVER,
)

TERMINAL_STATES: frozenset[RunState] = frozenset(
    {RunState.COMPLETE, RunState.PARTIAL, RunState.FAILED, RunState.STOPPED}
)
# Plain strings too, because the DB stores strings and the gate compares those.
TERMINAL_STATUSES: frozenset[str] = frozenset(s.value for s in TERMINAL_STATES)


def _build_transitions() -> dict[RunState, frozenset[RunState]]:
    table: dict[RunState, set[RunState]] = {s: set() for s in RunState}
    chain = (RunState.IDLE, *PIPELINE)
    for here, nxt in zip(chain, chain[1:]):
        table[here].add(nxt)
    table[RunState.DELIVER] |= {RunState.COMPLETE}
    active = [s for s in RunState if s not in TERMINAL_STATES]
    for s in active:  # any live state can fail, stop, end partial, or go to retry
        table[s] |= {RunState.FAILED, RunState.STOPPED, RunState.PARTIAL}
        if s is not RunState.RETRYING:
            table[s].add(RunState.RETRYING)
    table[RunState.RETRYING] |= set(PIPELINE)  # resume any stage after a retry
    return {s: frozenset(t) for s, t in table.items()}


ALLOWED_TRANSITIONS = _build_transitions()


class InvalidTransition(Exception):
    pass


def transition(
    session_factory: sessionmaker[Session],
    audit: AuditService,
    run_id: int,
    new_state: RunState,
    message: str | None = None,
) -> None:
    with session_factory() as session:
        run = session.get(ResearchRun, run_id)
        if run is None:
            raise InvalidTransition(f"run {run_id} not found")
        current = RunState(run.status)
        if new_state not in ALLOWED_TRANSITIONS[current]:
            raise InvalidTransition(f"{current.value} -> {new_state.value} is not allowed")
        values: dict[str, object] = {"status": new_state.value}
        if new_state in TERMINAL_STATES:
            values["finished_at"] = datetime.now(timezone.utc)
        result = session.execute(
            update(ResearchRun)
            .where(ResearchRun.id == run_id, ResearchRun.status == current.value)
            .values(**values)
        )
        session.commit()
        if result.rowcount != 1:
            raise InvalidTransition(f"run {run_id} changed state concurrently")
    audit.record(
        run_id,
        EventType.STATE_TRANSITION,
        step=new_state.value,
        message=message or f"{current.value} -> {new_state.value}",
        status="ok",
        metadata={"from": current.value, "to": new_state.value},
    )
