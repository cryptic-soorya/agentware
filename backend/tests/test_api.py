import asyncio

import httpx
import pytest
from fastapi import FastAPI

from app.agent.audit import AuditService
from app.agent.kill_switch import KillSwitch
from app.agent.orchestrator import Orchestrator, StageContext
from app.agent.safety_gate import SafetyGate
from app.agent.state import RunState
from app.api.routes import Services, router
from app.config import Settings
from app.db.models import ResearchRun
from app.db.session import get_session_factory, init_db, make_engine


def make_app(tmp_path, stages=None) -> FastAPI:
    engine = make_engine(tmp_path / "api.db")
    init_db(engine)
    factory = get_session_factory(engine)
    settings = Settings(_env_file=None)
    audit = AuditService(factory)
    gate = SafetyGate(settings, factory, audit)
    ks = KillSwitch(factory, audit, cancel_wait_seconds=0.5)
    orch = Orchestrator(factory, gate, audit, ks, stages or {})
    app = FastAPI()
    app.include_router(router)
    app.state.services = Services(settings, factory, audit, ks, orch)
    return app


def client(app: FastAPI) -> httpx.AsyncClient:
    # ASGI transport keeps everything on ONE event loop, which the orchestrator
    # needs (its tasks must outlive the request that started them).
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")


MISSION = {"name": "m", "research_question": "does X help Y?", "keywords": ["x"]}


async def make_mission(c) -> int:
    r = await c.post("/api/missions", json=MISSION)
    assert r.status_code == 201
    return r.json()["id"]


async def wait_terminal(c, run_id, tries=100):
    for _ in range(tries):
        body = (await c.get(f"/api/runs/{run_id}")).json()
        if body["status"] in {"COMPLETE", "PARTIAL", "FAILED", "STOPPED"}:
            return body
        await asyncio.sleep(0.02)
    raise AssertionError("run did not finish")


def test_mission_create_and_list(tmp_path):
    async def go():
        async with client(make_app(tmp_path)) as c:
            mid = await make_mission(c)
            missions = (await c.get("/api/missions")).json()
            assert [m["id"] for m in missions] == [mid]

    asyncio.run(go())


@pytest.mark.parametrize(
    "bad",
    [
        {**MISSION, "name": ""},
        {**MISSION, "research_question": "q" * 2001},
        {**MISSION, "keywords": ["k"] * 21},
        {**MISSION, "relevance_threshold": 1.5},
    ],
)
def test_mission_validation_rejects_bad_input(tmp_path, bad):
    async def go():
        async with client(make_app(tmp_path)) as c:
            assert (await c.post("/api/missions", json=bad)).status_code == 422

    asyncio.run(go())


def test_run_completes_and_trace_is_readable(tmp_path):
    async def go():
        async with client(make_app(tmp_path)) as c:
            mid = await make_mission(c)
            r = await c.post("/api/runs", json={"mission_id": mid})
            assert r.status_code == 202
            run = await wait_terminal(c, r.json()["id"])
            assert run["status"] == "COMPLETE"
            events = (await c.get(f"/api/runs/{run['id']}/events")).json()
            assert events[0]["event_type"] == "RUN_STARTED"
            assert events[-1]["event_type"] == "RUN_COMPLETED"

    asyncio.run(go())


def test_unknown_ids_return_404(tmp_path):
    async def go():
        async with client(make_app(tmp_path)) as c:
            assert (await c.post("/api/runs", json={"mission_id": 99})).status_code == 404
            assert (await c.get("/api/runs/99")).status_code == 404
            assert (await c.get("/api/runs/99/events")).status_code == 404
            assert (await c.post("/api/runs/99/stop")).status_code == 404

    asyncio.run(go())


def test_second_run_on_busy_mission_is_refused_then_allowed_after_finish(tmp_path):
    gate_open = asyncio.Event

    async def go():
        release = gate_open()

        async def slow(ctx: StageContext) -> None:
            await release.wait()

        app = make_app(tmp_path, {RunState.DISCOVER: slow})
        async with client(app) as c:
            mid = await make_mission(c)
            first = (await c.post("/api/runs", json={"mission_id": mid})).json()
            second = await c.post("/api/runs", json={"mission_id": mid})
            assert second.status_code == 409
            release.set()
            await wait_terminal(c, first["id"])
            third = await c.post("/api/runs", json={"mission_id": mid})
            assert third.status_code == 202
            await wait_terminal(c, third.json()["id"])

    asyncio.run(go())


def test_stop_endpoint_kills_a_running_run_mid_flight(tmp_path):
    async def go():
        async def hang(ctx: StageContext) -> None:
            await asyncio.sleep(60)

        app = make_app(tmp_path, {RunState.EVALUATE: hang})
        async with client(app) as c:
            mid = await make_mission(c)
            run_id = (await c.post("/api/runs", json={"mission_id": mid})).json()["id"]
            for _ in range(100):  # wait until the run is actually inside the hanging stage
                if (await c.get(f"/api/runs/{run_id}")).json()["status"] == "EVALUATE":
                    break
                await asyncio.sleep(0.02)
            stop = await c.post(f"/api/runs/{run_id}/stop")
            assert stop.status_code == 200
            assert stop.json()["cancelled_tasks"] == 1
            body = (await c.get(f"/api/runs/{run_id}")).json()
            assert body["status"] == "STOPPED"
            assert body["stop_requested"] is True
            kinds = [e["event_type"] for e in (await c.get(f"/api/runs/{run_id}/events")).json()]
            assert "STOP_REQUESTED" in kinds and "RUN_STOPPED" in kinds
            # Stopping again is harmless (idempotent) and says so.
            again = await c.post(f"/api/runs/{run_id}/stop")
            assert again.json()["already_stopped"] is True

    asyncio.run(go())


def test_stopping_a_completed_run_does_not_rewrite_its_history(tmp_path):
    async def go():
        app = make_app(tmp_path)
        async with client(app) as c:
            mid = await make_mission(c)
            run_id = (await c.post("/api/runs", json={"mission_id": mid})).json()["id"]
            await wait_terminal(c, run_id)
            assert (await c.post(f"/api/runs/{run_id}/stop")).json()["already_stopped"] is True
            assert (await c.get(f"/api/runs/{run_id}")).json()["status"] == "COMPLETE"

    asyncio.run(go())


def test_list_runs_limit_is_bounded(tmp_path):
    async def go():
        async with client(make_app(tmp_path)) as c:
            assert (await c.get("/api/runs?limit=0")).status_code == 200
            assert (await c.get("/api/runs?limit=100000")).status_code == 200

    asyncio.run(go())


# ---------- papers (read only) ----------


def seed_papers(tmp_path):
    from app.db.models import Paper, PaperAnalysis

    app = make_app(tmp_path)
    factory = app.state.services.session_factory
    with factory() as s:
        kept = Paper(external_id="1", source="arxiv", title="Kept", status="ACTIVE", stage="ANALYZED")
        gone = Paper(external_id="2", source="arxiv", title="Gone", status="DISCARDED",
                     stage="EVALUATED", decision_reason="off topic")
        s.add_all([kept, gone])
        s.flush()
        s.add(PaperAnalysis(paper_id=kept.id, problem="p", key_findings=["f"], abstract_only=True))
        s.commit()
        return app, kept.id, gone.id


def test_papers_list_includes_discarded_with_reason(tmp_path):
    async def go():
        app, _, _ = seed_papers(tmp_path)
        async with client(app) as c:
            body = (await c.get("/api/papers")).json()
            assert {p["title"] for p in body} == {"Kept", "Gone"}
            gone = next(p for p in body if p["title"] == "Gone")
            assert gone["decision_reason"] == "off topic"
            only = (await c.get("/api/papers", params={"status": "DISCARDED"})).json()
            assert [p["title"] for p in only] == ["Gone"]

    asyncio.run(go())


def test_paper_detail_has_analysis_only_when_one_exists(tmp_path):
    async def go():
        app, kept_id, gone_id = seed_papers(tmp_path)
        async with client(app) as c:
            kept = (await c.get(f"/api/papers/{kept_id}")).json()
            assert kept["analysis"]["problem"] == "p"
            assert kept["analysis"]["abstract_only"] is True
            assert (await c.get(f"/api/papers/{gone_id}")).json()["analysis"] is None
            assert (await c.get("/api/papers/9999")).status_code == 404

    asyncio.run(go())
