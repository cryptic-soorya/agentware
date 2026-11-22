import asyncio

import pytest

from app.agent.audit import AuditError, AuditService
from app.agent.kill_switch import KillSwitch, RunNotFound
from app.agent.safety_gate import BlockCode, GateBlocked, SafetyGate
from app.config import Settings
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
        run = ResearchRun(mission_id=m.id, status="ANALYZE")
        s.add(run)
        s.commit()
        run_id = run.id
    audit = AuditService(factory)
    gate = SafetyGate(Settings(_env_file=None), factory, audit)
    ks = KillSwitch(factory, audit, cancel_wait_seconds=0.3)
    return ks, gate, audit, factory, run_id


def run_async(coro):
    return asyncio.run(coro)


def test_stop_cancels_in_flight_task_and_marks_stopped(env):
    ks, _, audit, factory, run_id = env

    async def scenario():
        started = asyncio.Event()

        async def long_job():
            started.set()
            await asyncio.sleep(60)  # stands in for a slow LLM call or download

        task = asyncio.create_task(long_job())
        ks.track(run_id, task)
        await started.wait()
        result = await ks.stop(run_id, "test stop")
        return task, result

    task, result = run_async(scenario())
    assert task.cancelled()
    assert result.cancelled_tasks == 1 and result.stuck_tasks == 0
    assert result.latency_ms < 1000  # recorded, and well under a second here
    with factory() as s:
        run = s.get(ResearchRun, run_id)
        assert run.status == "STOPPED" and run.stop_requested is True
        assert run.stopped_reason == "test stop" and run.finished_at is not None
    types = [e.event_type for e in audit.list_events(run_id)]
    assert types == ["STOP_REQUESTED", "RUN_STOPPED"]
    stopped = audit.list_events(run_id)[-1]
    assert stopped.metadata_json["latency_ms"] == result.latency_ms


def test_gate_blocks_new_calls_after_stop(env):
    ks, gate, _, _, run_id = env
    run_async(ks.stop(run_id))
    for call in (
        lambda: gate.authorize_tool(run_id, "arxiv_search"),
        lambda: gate.authorize_llm(run_id, 10, endpoint="http://localhost:11434/api/chat"),
        lambda: gate.authorize_paper(run_id),
    ):
        with pytest.raises(GateBlocked) as exc:
            call()
        assert exc.value.code in {BlockCode.STOPPED, BlockCode.RUN_NOT_ACTIVE}


def test_working_loop_stops_mid_run_and_makes_no_more_gate_calls(env):
    """The realistic case: a task looping through gated steps is stopped between them."""
    ks, gate, audit, _, run_id = env
    steps_done = []

    async def scenario():
        async def pipeline():
            for i in range(1000):
                gate.authorize_tool(run_id, "arxiv_search")  # raises once stopped
                steps_done.append(i)
                await asyncio.sleep(0.01)

        task = asyncio.create_task(pipeline())
        ks.track(run_id, task)
        await asyncio.sleep(0.05)
        count_at_stop = len(steps_done)
        await ks.stop(run_id)
        await asyncio.sleep(0.1)  # give any straggler a chance to misbehave
        return count_at_stop

    count_at_stop = run_async(scenario())
    assert 0 < count_at_stop < 1000
    assert len(steps_done) <= count_at_stop + 1  # nothing ran after the stop


def test_task_that_ignores_cancel_is_reported_not_hidden(env):
    ks, _, audit, factory, run_id = env

    async def scenario():
        release = asyncio.Event()

        async def stubborn():
            while not release.is_set():
                try:
                    await asyncio.sleep(0.05)
                except asyncio.CancelledError:
                    pass  # swallows cancellation

        task = asyncio.create_task(stubborn())
        ks.track(run_id, task)
        await asyncio.sleep(0.01)
        result = await ks.stop(run_id)
        release.set()
        await task
        return result

    result = run_async(scenario())
    assert result.stuck_tasks == 1
    with factory() as s:
        assert s.get(ResearchRun, run_id).status == "STOPPED"  # still stopped; gate blocks it
    assert "ERROR" in [e.event_type for e in audit.list_events(run_id)]


def test_stop_is_idempotent(env):
    ks, _, audit, _, run_id = env
    run_async(ks.stop(run_id))
    second = run_async(ks.stop(run_id))
    assert second.already_stopped is True
    assert [e.event_type for e in audit.list_events(run_id)].count("RUN_STOPPED") == 1


def test_stop_unknown_run_raises(env):
    ks, *_ = env
    with pytest.raises(RunNotFound):
        run_async(ks.stop(99999))


def test_stop_still_works_when_audit_is_broken(env):
    ks, _, audit, factory, run_id = env

    def broken(*a, **k):
        raise AuditError("db down")

    audit.record = broken
    result = run_async(ks.stop(run_id))
    assert result.already_stopped is False
    with factory() as s:
        assert s.get(ResearchRun, run_id).status == "STOPPED"


def test_stop_with_no_tracked_tasks_is_fine(env):
    ks, _, _, _, run_id = env
    result = run_async(ks.stop(run_id))
    assert (result.cancelled_tasks, result.stuck_tasks) == (0, 0)
