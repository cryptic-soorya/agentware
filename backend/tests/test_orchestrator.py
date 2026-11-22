import asyncio

import pytest
from sqlalchemy import update

from app.agent.audit import AuditService
from app.agent.kill_switch import KillSwitch
from app.agent.orchestrator import Orchestrator, StageContext
from app.agent.safety_gate import SafetyGate
from app.agent.state import PIPELINE, RunState
from app.config import Settings
from app.db.models import Mission, ResearchRun
from app.db.session import get_session_factory, init_db, make_engine


def build(tmp_path, stages=None, **settings):
    engine = make_engine(tmp_path / "t.db")
    init_db(engine)
    factory = get_session_factory(engine)
    with factory() as s:
        m = Mission(name="m", research_question="q")
        s.add(m)
        s.commit()
        mission_id = m.id
    audit = AuditService(factory)
    gate = SafetyGate(Settings(_env_file=None, **settings), factory, audit)
    ks = KillSwitch(factory, audit, cancel_wait_seconds=0.3)
    orch = Orchestrator(factory, gate, audit, ks, stages or {})
    return orch, ks, audit, factory, mission_id


def run_to_end(orch, mission_id):
    async def go():
        run_id = orch.launch(mission_id)
        await asyncio.gather(*orch.kill_switch._tasks[run_id], return_exceptions=True)
        return run_id

    return asyncio.run(go())


def final(factory, run_id):
    with factory() as s:
        return s.get(ResearchRun, run_id)


def types(audit, run_id):
    return [e.event_type for e in audit.list_events(run_id)]


def test_stub_pipeline_completes_unattended_with_full_trace(tmp_path):
    orch, _, audit, factory, mid = build(tmp_path)
    run_id = run_to_end(orch, mid)
    run = final(factory, run_id)
    assert run.status == "COMPLETE" and run.finished_at is not None
    steps = [e.step for e in audit.list_events(run_id) if e.event_type == "STATE_TRANSITION"]
    assert steps == [s.value for s in PIPELINE] + ["COMPLETE"]
    assert types(audit, run_id)[0] == "RUN_STARTED" and types(audit, run_id)[-1] == "RUN_COMPLETED"


def test_stage_failure_ends_failed_and_skips_later_stages(tmp_path):
    ran = []

    async def boom(ctx: StageContext):
        raise ValueError("source exploded")

    async def later(ctx: StageContext):
        ran.append("later")

    orch, _, audit, factory, mid = build(tmp_path, {RunState.NORMALIZE: boom, RunState.EVALUATE: later})
    run_id = run_to_end(orch, mid)
    run = final(factory, run_id)
    assert run.status == "FAILED" and run.errors == 1
    assert ran == []
    assert "ERROR" in types(audit, run_id)  # failure is visible (rule 11)


def test_budget_block_ends_partial_not_failed(tmp_path):
    async def greedy(ctx: StageContext):
        ctx.gate.authorize_paper(ctx.run_id)
        ctx.gate.authorize_paper(ctx.run_id)  # second one exceeds the cap of 1

    orch, _, audit, factory, mid = build(tmp_path, {RunState.EVALUATE: greedy}, max_papers_per_run=1)
    run_id = run_to_end(orch, mid)
    assert final(factory, run_id).status == "PARTIAL"
    assert "GATE_BLOCK" in types(audit, run_id)


def test_forbidden_tool_in_stage_fails_the_run_and_is_audited(tmp_path):
    async def injected(ctx: StageContext):
        ctx.gate.authorize_tool(ctx.run_id, "send_email")  # what a hostile paper might demand

    orch, _, audit, factory, mid = build(tmp_path, {RunState.EXTRACT: injected})
    run_id = run_to_end(orch, mid)
    assert final(factory, run_id).status == "FAILED"
    blocks = [e for e in audit.list_events(run_id) if e.event_type == "GATE_BLOCK"]
    assert blocks and blocks[0].metadata_json["code"] == "TOOL_NOT_ALLOWED"


def test_errors_recorded_inside_stages_end_partial(tmp_path):
    async def one_bad_paper(ctx: StageContext):
        # a stage isolates a per-paper failure and records it, then carries on
        with ctx.session_factory() as s:
            s.execute(update(ResearchRun).where(ResearchRun.id == ctx.run_id).values(errors=1))
            s.commit()

    orch, _, _, factory, mid = build(tmp_path, {RunState.ANALYZE: one_bad_paper})
    assert final(factory, run_to_end(orch, mid)).status == "PARTIAL"


def test_kill_switch_mid_run_stops_and_nothing_overwrites_it(tmp_path):
    ran_after = []

    async def slow(ctx: StageContext):
        await asyncio.sleep(60)

    async def after(ctx: StageContext):
        ran_after.append(ctx.run_id)

    orch, ks, audit, factory, mid = build(tmp_path, {RunState.EVALUATE: slow, RunState.RETRIEVE: after})

    async def scenario():
        run_id = orch.launch(mid)
        await asyncio.sleep(0.1)  # let it reach EVALUATE
        result = await ks.stop(run_id, "demo stop")
        await asyncio.sleep(0.1)
        return run_id, result

    run_id, result = asyncio.run(scenario())
    run = final(factory, run_id)
    assert run.status == "STOPPED" and run.stopped_reason == "demo stop"
    assert result.cancelled_tasks == 1 and ran_after == []
    assert "RUN_COMPLETED" not in types(audit, run_id)


def test_stop_between_stages_is_noticed_without_any_gated_call(tmp_path):
    ran_after = []

    async def set_stop_flag(ctx: StageContext):
        with ctx.session_factory() as s:  # simulates a stop request landing mid-stage
            s.execute(update(ResearchRun).where(ResearchRun.id == ctx.run_id).values(stop_requested=True))
            s.commit()

    async def after(ctx: StageContext):
        ran_after.append(1)

    orch, _, audit, factory, mid = build(tmp_path, {RunState.NORMALIZE: set_stop_flag, RunState.DEDUPLICATE: after})
    run_id = run_to_end(orch, mid)
    assert ran_after == []  # the between-stage check caught it
    assert final(factory, run_id).status != "COMPLETE"


def test_late_complete_cannot_overwrite_a_stop(tmp_path):
    async def stopped_behind_our_back(ctx: StageContext):
        with ctx.session_factory() as s:
            s.execute(update(ResearchRun).where(ResearchRun.id == ctx.run_id).values(status="STOPPED"))
            s.commit()

    # last stage flips status to STOPPED, then the orchestrator tries to finish
    orch, _, audit, factory, mid = build(tmp_path, {RunState.DELIVER: stopped_behind_our_back})
    run_id = run_to_end(orch, mid)
    assert final(factory, run_id).status == "STOPPED"
    assert "RUN_COMPLETED" not in types(audit, run_id)


def test_stopping_a_finished_run_does_not_rewrite_it(tmp_path):
    orch, ks, _, factory, mid = build(tmp_path)
    run_id = run_to_end(orch, mid)
    result = asyncio.run(ks.stop(run_id))
    assert result.already_stopped is True  # "nothing to stop"
    assert final(factory, run_id).status == "COMPLETE"


def test_run_is_idempotent_to_launch_twice_as_separate_runs(tmp_path):
    orch, _, _, factory, mid = build(tmp_path)
    a, b = run_to_end(orch, mid), run_to_end(orch, mid)
    assert a != b and final(factory, a).status == final(factory, b).status == "COMPLETE"
