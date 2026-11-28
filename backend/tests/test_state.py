import pytest
from sqlalchemy import update

from app.agent.audit import AuditService
from app.agent.state import (
    ALLOWED_TRANSITIONS, PIPELINE, TERMINAL_STATES, InvalidTransition, RunState, transition,
)
from app.db.models import Mission, ResearchRun
from app.db.session import get_session_factory, init_db, make_engine


@pytest.fixture
def env(tmp_path):
    engine = make_engine(tmp_path / "t.db")
    init_db(engine)
    factory = get_session_factory(engine)
    with factory() as s:
        m = Mission(name="m", research_question="q")
        s.add(m)
        s.commit()
        run = ResearchRun(mission_id=m.id)
        s.add(run)
        s.commit()
        run_id = run.id
    return factory, AuditService(factory), run_id


def status(factory, run_id):
    with factory() as s:
        return s.get(ResearchRun, run_id).status


def test_pipeline_matches_plan_section_7():
    assert [s.value for s in PIPELINE] == [
        "DISCOVER", "NORMALIZE", "DEDUPLICATE", "EVALUATE", "RETRIEVE", "EXTRACT",
        "ANALYZE", "CLAIMS", "COMPARE", "SYNTHESIZE", "SAVE", "DELIVER",
    ]


def test_happy_path_walks_every_stage_and_audits_each(env):
    factory, audit, run_id = env
    for state in (*PIPELINE, RunState.COMPLETE):
        transition(factory, audit, run_id, state)
    assert status(factory, run_id) == "COMPLETE"
    events = audit.list_events(run_id)
    assert len(events) == len(PIPELINE) + 1
    assert all(e.event_type == "STATE_TRANSITION" for e in events)
    with factory() as s:
        assert s.get(ResearchRun, run_id).finished_at is not None


@pytest.mark.parametrize("terminal", sorted(TERMINAL_STATES, key=lambda s: s.value))
def test_terminal_states_have_no_exits(terminal):
    assert ALLOWED_TRANSITIONS[terminal] == frozenset()


def test_cannot_skip_stages(env):
    factory, audit, run_id = env
    with pytest.raises(InvalidTransition):
        transition(factory, audit, run_id, RunState.SAVE)  # IDLE -> SAVE
    assert status(factory, run_id) == "IDLE"


def test_cannot_go_backwards(env):
    factory, audit, run_id = env
    transition(factory, audit, run_id, RunState.DISCOVER)
    transition(factory, audit, run_id, RunState.NORMALIZE)
    with pytest.raises(InvalidTransition):
        transition(factory, audit, run_id, RunState.DISCOVER)


def test_stopped_cannot_be_overwritten_by_complete(env):
    """The rule from the kill-switch task: a late COMPLETE must not erase a STOPPED."""
    factory, audit, run_id = env
    transition(factory, audit, run_id, RunState.DISCOVER)
    transition(factory, audit, run_id, RunState.STOPPED)
    for target in (RunState.COMPLETE, RunState.DISCOVER, RunState.FAILED):
        with pytest.raises(InvalidTransition):
            transition(factory, audit, run_id, target)
    assert status(factory, run_id) == "STOPPED"


def test_concurrent_change_is_detected(env):
    """If the status changes between read and write, the swap must fail, not overwrite."""
    factory, audit, run_id = env
    transition(factory, audit, run_id, RunState.DISCOVER)
    # Simulate the kill switch winning the race by changing status behind our back
    real_get = type(factory()).get

    def racing_get(self, *a, **k):
        run = real_get(self, *a, **k)
        with factory() as other:
            other.execute(update(ResearchRun).where(ResearchRun.id == run_id).values(status="STOPPED"))
            other.commit()
        return run

    import unittest.mock as mock
    with mock.patch("sqlalchemy.orm.Session.get", racing_get):
        with pytest.raises(InvalidTransition):
            transition(factory, audit, run_id, RunState.NORMALIZE)
    assert status(factory, run_id) == "STOPPED"


def test_retrying_resumes_a_stage_and_unknown_run_raises(env):
    factory, audit, run_id = env
    transition(factory, audit, run_id, RunState.DISCOVER)
    transition(factory, audit, run_id, RunState.RETRYING)
    transition(factory, audit, run_id, RunState.DISCOVER)
    with pytest.raises(InvalidTransition):
        transition(factory, audit, 99999, RunState.DISCOVER)
