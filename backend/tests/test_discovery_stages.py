"""DISCOVER/NORMALIZE/DEDUPLICATE through the real orchestrator and gate,
with a fake fetcher so no network is used."""

import asyncio
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from app.agent.audit import AuditService
from app.agent.kill_switch import KillSwitch
from app.agent.orchestrator import Orchestrator
from app.agent.safety_gate import SafetyGate
from app.agent.stages.discovery import build_query, make_discovery_stages
from app.config import Settings
from app.db.models import Mission, Paper, ResearchRun
from app.db.session import get_session_factory, init_db, make_engine
from app.sources.arxiv import (
    ArxivClient, FeedTooLargeError, FetchResult, FetchTimeout,
)

BODY = (Path(__file__).resolve().parents[2] / "fixtures" / "arxiv" / "normal.xml").read_text()


class Fetcher:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.urls: list[str] = []

    def __call__(self, url):
        self.urls.append(url)
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def setup(tmp_path, fetcher, keywords=("graph neural networks",), **settings):
    engine = make_engine(tmp_path / "t.db")
    init_db(engine)
    factory = get_session_factory(engine)
    with factory() as s:
        m = Mission(name="m", research_question="q", keywords=list(keywords))
        s.add(m)
        s.commit()
        mission_id = m.id
    cfg = Settings(_env_file=None, **settings)
    audit = AuditService(factory)
    gate = SafetyGate(cfg, factory, audit)
    client = ArxivClient(gate, fetch=fetcher, sleep=lambda s: None)
    stages = make_discovery_stages(client, cfg)
    orch = Orchestrator(factory, gate, audit, KillSwitch(factory, audit), stages)
    return orch, audit, factory, mission_id


def run(orch, mission_id):
    async def go():
        run_id = orch.launch(mission_id)
        await asyncio.gather(*orch.kill_switch._tasks[run_id], return_exceptions=True)
        return run_id

    return asyncio.run(go())


def steps(audit, run_id, event_type):
    return [e for e in audit.list_events(run_id) if e.event_type == event_type]


def test_build_query_quotes_and_drops_embedded_quotes():
    assert build_query(['a b', 'x"y']) == 'all:"a b" OR all:"x y"'
    assert build_query(["", "  "]) == ""


def test_happy_path_stores_papers_and_audits_counts(tmp_path):
    fetcher = Fetcher(FetchResult(200, BODY, size_bytes=len(BODY)))
    orch, audit, factory, mid = setup(tmp_path, fetcher)
    run_id = run(orch, mid)
    with factory() as s:
        assert s.query(Paper).count() == 3
        r = s.get(ResearchRun, run_id)
        assert r.status == "COMPLETE" and r.papers_found == 3 and r.errors == 0
    dedup = steps(audit, run_id, "DECISION")[-1]
    assert dedup.step == "DEDUPLICATE" and dedup.metadata_json["new"] == 3
    q = parse_qs(urlparse(fetcher.urls[0]).query)["search_query"][0]
    assert q == 'all:"graph neural networks"'


def test_second_run_adds_nothing(tmp_path):
    fetcher = Fetcher(FetchResult(200, BODY), FetchResult(200, BODY))
    orch, audit, factory, mid = setup(tmp_path, fetcher)
    run(orch, mid)
    run_id = run(orch, mid)
    with factory() as s:
        assert s.query(Paper).count() == 3
    last = [e for e in steps(audit, run_id, "DECISION") if e.step == "DEDUPLICATE"][0]
    assert last.metadata_json == {"new": 0, "duplicates": 3}


def test_source_failure_is_audited_and_run_ends_partial(tmp_path):
    orch, audit, factory, mid = setup(tmp_path, Fetcher(FetchTimeout("slow")))
    run_id = run(orch, mid)
    with factory() as s:
        r = s.get(ResearchRun, run_id)
        assert r.status == "PARTIAL" and r.errors == 1 and s.query(Paper).count() == 0
    errs = steps(audit, run_id, "ERROR")
    assert len(errs) == 1 and "ArxivTimeoutError" in errs[0].message


def test_oversized_feed_is_audited_not_silent(tmp_path):
    orch, audit, factory, mid = setup(tmp_path, Fetcher(FeedTooLargeError("over cap")))
    run_id = run(orch, mid)
    errs = steps(audit, run_id, "ERROR")
    assert len(errs) == 1 and "FeedTooLargeError" in errs[0].message
    with factory() as s:
        assert s.get(ResearchRun, run_id).status == "PARTIAL"


def test_mission_without_keywords_is_a_visible_error(tmp_path):
    fetcher = Fetcher()
    orch, audit, factory, mid = setup(tmp_path, fetcher, keywords=())
    run_id = run(orch, mid)
    assert fetcher.urls == []  # no query, so no network call at all
    assert len(steps(audit, run_id, "ERROR")) == 1


def test_domain_outside_allowlist_blocks_the_run(tmp_path):
    fetcher = Fetcher()
    orch, audit, factory, mid = setup(tmp_path, fetcher, allowed_domains=("example.org",))
    run_id = run(orch, mid)
    assert fetcher.urls == []  # the gate refused before any fetch
    assert steps(audit, run_id, "GATE_BLOCK")
    with factory() as s:
        assert s.get(ResearchRun, run_id).status == "FAILED"
