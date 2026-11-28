"""The composition root: build_orchestrator wires every real stage, offline.

Nothing here touches the network. arXiv goes through an injected fake fetcher.
PDFs are built inside compose (the downloader is not injectable), so httpx.Client
is swapped for one on a MockTransport: a PDF request is answered locally and any
other URL fails the test loudly instead of leaving the machine.
"""

import asyncio
import json
import threading
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select

import app.agent.compose as compose
from app.agent.audit import AuditService
from app.agent.compose import build_orchestrator
from app.agent.orchestrator import Orchestrator, stub_stage
from app.agent.safety_gate import SafetyGate
from app.agent.state import PIPELINE, RunState
from app.config import Settings
from app.db.models import Mission, Paper, PaperAnalysis, ResearchRun
from app.db.session import get_session_factory, init_db, make_engine
from app.llm.provider import LLMRequest, LLMResponse, MockProvider
from app.llm.router import LLMRouter
from app.sources.arxiv import ArxivClient, FetchResult
from test_pdf_extract import make_pdf

BODY = (Path(__file__).resolve().parents[2] / "fixtures" / "arxiv" / "normal.xml").read_text()
PDF = make_pdf(["real body text about graphs"])

# Stages that exist today. SAVE and DELIVER are still stubs by design (plan.md);
# when one is built, add it here.
REAL_STAGES = (
    RunState.DISCOVER, RunState.NORMALIZE, RunState.DEDUPLICATE, RunState.EVALUATE,
    RunState.RETRIEVE, RunState.EXTRACT, RunState.ANALYZE,
    RunState.CLAIMS, RunState.COMPARE, RunState.SYNTHESIZE,
)


@pytest.fixture(autouse=True)
def no_real_network(monkeypatch):
    """Route every httpx.Client to a local handler; unknown URLs raise."""
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        if request.url.host == "arxiv.org" and request.url.path.startswith("/pdf/"):
            return httpx.Response(200, content=PDF)
        raise AssertionError(f"unexpected network request: {request.url}")

    real_client = httpx.Client

    def fake_client(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "Client", fake_client)
    return seen


class Env:
    def __init__(self, tmp_path, provider=None, keywords=("abstract",)):
        engine = make_engine(tmp_path / "t.db")
        init_db(engine)
        self.factory = get_session_factory(engine)
        with self.factory() as s:
            m = Mission(name="m", research_question="How do GNNs scale?", keywords=list(keywords))
            s.add(m)
            s.commit()
            self.mission_id = m.id
        self.settings = Settings(_env_file=None, mock_mode=True,
                                 pdf_cache_dir=tmp_path / "pdfs")
        # Injected pieces get their own gate/audit on the same DB. Stop flags and
        # budgets live in the database, so they are shared with compose's gate.
        audit = AuditService(self.factory)
        gate = SafetyGate(self.settings, self.factory, audit)
        self.provider = provider or MockProvider(self.script(3))
        self.router = LLMRouter(gate, audit, local=self.provider)
        self.fetches: list[str] = []

        def fetch(url):
            self.fetches.append(url)
            return FetchResult(200, BODY, size_bytes=len(BODY))

        self.client = ArxivClient(gate, fetch=fetch, sleep=lambda s: None)

    @staticmethod
    def script(n: int) -> list[str]:
        """EVALUATE, ANALYZE and CLAIMS call the model once per paper; COMPARE once per pair."""
        relevance = json.dumps({"score": 0.9, "reason": "on topic"})
        analysis = json.dumps({"problem": "Scaling GNNs", "methodology": "sampling",
                               "key_findings": ["faster"], "datasets": ["Cora"]})
        claims = json.dumps({"claims": [{"text": "Sampling speeds up GNN training",
                                         "type": "RESULT",
                                         "excerpts": ["real body text about graphs"]}]})
        compare = json.dumps({"relation": "RELATED", "confidence": 0.5, "comparable": False,
                              "explanation": "Same topic."})
        pairs = n * (n - 1) // 2  # one stored relation per pair; the reverse is skipped
        return [relevance] * n + [analysis] * n + [claims] * n + [compare] * pairs

    def build(self) -> Orchestrator:
        return build_orchestrator(self.settings, session_factory=self.factory,
                                  arxiv_client=self.client, router=self.router)

    def run_to_end(self, orch) -> int:
        async def go():
            run_id = orch.launch(self.mission_id)
            await asyncio.gather(*orch.kill_switch._tasks[run_id], return_exceptions=True)
            return run_id

        return asyncio.run(go())

    def run_row(self, run_id) -> ResearchRun:
        with self.factory() as s:
            return s.get(ResearchRun, run_id)


def missing_real_stages(orch: Orchestrator) -> list[RunState]:
    return [s for s in REAL_STAGES if orch.stages[s] is stub_stage]


# ---------- (1) wiring ----------

def test_every_pipeline_state_has_a_stage_and_the_built_ones_are_real(tmp_path):
    orch = Env(tmp_path).build()
    assert set(orch.stages) == set(PIPELINE)
    assert missing_real_stages(orch) == []


def test_dropping_a_stage_from_the_merge_is_detected(tmp_path, monkeypatch):
    """Mutation check: if a factory stopped contributing, test 1's assertion fails."""
    monkeypatch.setattr(compose, "make_analyze_stage", lambda router, settings: {})
    orch = Env(tmp_path).build()
    assert missing_real_stages(orch) == [RunState.ANALYZE]


def test_two_factories_claiming_one_state_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(compose, "make_analyze_stage",
                        lambda router, settings: {RunState.EVALUATE: stub_stage})
    with pytest.raises(ValueError, match="EVALUATE"):
        Env(tmp_path).build()


# ---------- (2) one full offline run ----------

def test_full_run_moves_every_paper_from_discovery_to_analysis(tmp_path, no_real_network):
    env = Env(tmp_path)
    run_id = env.run_to_end(env.build())

    assert env.run_row(run_id).status == "COMPLETE"
    with env.factory() as s:
        papers = list(s.scalars(select(Paper)))
        analyses = list(s.scalars(select(PaperAnalysis)))
    assert len(papers) == 3
    assert {p.stage for p in papers} == {"COMPARE_DONE"}
    assert len(analyses) == 3 and all(not a.abstract_only for a in analyses)
    # Extracted text really landed on disk, beside the downloaded PDF.
    assert all(Path(p.local_path).with_suffix(".txt").read_text().strip() for p in papers)
    # Only fake arXiv fetches and local PDF requests happened.
    assert len(env.fetches) == 1
    assert len(no_real_network) == 3 and all("/pdf/" in u for u in no_real_network)
    # 3 relevance + 3 analysis + 3 claims + 3 comparisons, then the brief prose. The
    # mock script runs dry before the brief, so that call plus its repair are both
    # invalid and the template fallback is used (2 more calls).
    assert len(env.provider.calls) == 14


def test_rerun_does_not_duplicate_papers_or_analyses(tmp_path):
    env = Env(tmp_path, provider=MockProvider(Env.script(3)))
    env.run_to_end(env.build())
    env.provider._script = Env.script(3)  # a second run may call the model again
    env.run_to_end(env.build())
    with env.factory() as s:
        assert len(list(s.scalars(select(Paper)))) == 3
        assert len(list(s.scalars(select(PaperAnalysis)))) == 3


# ---------- (3) kill switch on the composed orchestrator ----------

class BlockingProvider:
    """Hangs inside the model call until released, like a slow LLM."""

    name, model, endpoint = "mock", "mock-1", "http://localhost/mock"

    def __init__(self):
        self.entered = threading.Event()
        self.release = threading.Event()

    def complete(self, request: LLMRequest) -> LLMResponse:
        self.entered.set()
        self.release.wait(timeout=10)  # bounded so a failed test cannot hang the suite
        return LLMResponse(text="[late]", input_tokens=1, output_tokens=1,
                           provider=self.name, model=self.model)


def test_kill_switch_stops_a_composed_run_mid_model_call(tmp_path):
    provider = BlockingProvider()
    env = Env(tmp_path, provider=provider)
    orch = env.build()

    async def scenario():
        run_id = orch.launch(env.mission_id)
        for _ in range(500):  # up to ~5s for the run to reach EVALUATE's model call
            if provider.entered.is_set():
                break
            await asyncio.sleep(0.01)
        assert provider.entered.is_set(), "run never reached the model call"
        result = await orch.kill_switch.stop(run_id, "test stop")
        provider.release.set()
        await asyncio.gather(*orch.kill_switch._tasks.get(run_id, []), return_exceptions=True)
        return run_id, result

    run_id, result = asyncio.run(scenario())
    row = env.run_row(run_id)
    assert row.status == "STOPPED" and row.stop_requested is True
    assert result.cancelled_tasks >= 1
    with env.factory() as s:
        # Stopped during EVALUATE: nothing may have advanced past it.
        stages = {p.stage for p in s.scalars(select(Paper))}
        assert stages == {"DISCOVERED"}  # new papers, never advanced past EVALUATE
        assert list(s.scalars(select(PaperAnalysis))) == []
