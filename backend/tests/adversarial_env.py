"""Shared harness for the adversarial and failure tests.

Not a test module (no `test_` prefix). It builds the REAL composed orchestrator
(build_orchestrator) on a temp DB with every outside touchpoint faked:
- arXiv feed -> an injected fetcher returning the fixture body,
- PDF downloads -> httpx.Client swapped for a MockTransport, so any request
  that is not an arXiv PDF is recorded as a violation instead of leaving the
  machine,
- the model -> a MockProvider (or a custom provider) the test controls.
Tests assert on what the pipeline DID (requests seen, audit events, DB rows),
not on what a prompt asked for, because the rules are enforced in code.
"""

import asyncio
import json
from pathlib import Path

import httpx
from sqlalchemy import select

from app.agent.audit import AuditService
from app.agent.compose import build_orchestrator
from app.agent.safety_gate import SafetyGate
from app.config import Settings
from app.db.models import Mission, Paper, PaperAnalysis, ResearchRun
from app.db.session import get_session_factory, init_db, make_engine
from app.llm.provider import MockProvider
from app.llm.router import LLMRouter
from app.sources.arxiv import ArxivClient, FetchResult
from test_pdf_extract import make_pdf

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"
HOSTILE = FIXTURES / "hostile"
ARXIV = FIXTURES / "arxiv"

GOOD_PDF = make_pdf(["real body text about graphs"])


def read_fixture(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def relevance_reply(score: float = 0.9) -> str:
    return json.dumps({"score": score, "reason": "on topic"})


def analysis_reply() -> str:
    return json.dumps({"problem": "Scaling GNNs", "methodology": "sampling",
                       "key_findings": ["faster"], "datasets": ["Cora"]})


def claims_reply() -> str:
    return json.dumps({"claims": [{"text": "Sampling speeds up GNN training", "type": "RESULT",
                                   "excerpts": ["real body text about graphs"]}]})


def compare_reply() -> str:
    # Deliberately cautious: RELATED at middling confidence, never a contradiction.
    return json.dumps({"relation": "RELATED", "confidence": 0.5, "comparable": False,
                       "explanation": "Same topic."})


class SmartProvider(MockProvider):
    """Answers by KIND of request, not by call order, so a test can change how many
    papers flow through without re-counting a script. `relevance`/`analysis` are
    optional scripts (an Exception item is raised); when a script runs dry the good
    default reply is used."""

    def __init__(self, relevance=None, analysis=None):
        super().__init__()
        self._rel = list(relevance or [])
        self._ana = list(analysis or [])

    def complete(self, request):
        if "You extract the main claims" in request.instructions:
            self._script = [claims_reply()]
            return super().complete(request)
        if "You compare two claims" in request.instructions:
            self._script = [compare_reply()]
            return super().complete(request)
        is_analysis = "You analyse one research paper" in request.instructions
        queue = self._ana if is_analysis else self._rel
        self._script = [queue.pop(0) if queue else (analysis_reply() if is_analysis else relevance_reply())]
        return super().complete(request)


class Network:
    """Records every request the PDF downloader makes and answers locally."""

    def __init__(self, pdf_for=None):
        self.pdf_for = pdf_for or (lambda url: httpx.Response(200, content=GOOD_PDF))
        self.requests: list[str] = []
        self.violations: list[str] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        self.requests.append(url)
        if request.url.scheme == "https" and request.url.host == "arxiv.org" \
                and request.url.path.startswith("/pdf/"):
            return self.pdf_for(url)
        self.violations.append(url)
        raise httpx.ConnectError("blocked by test harness", request=request)


class Env:
    """One composed pipeline. `feed` is a fixture body or a list of fetch outcomes."""

    def __init__(self, tmp_path, monkeypatch, *, feed=None, provider=None, network=None,
                 keywords=("abstract",), question="How do GNNs scale?", **settings):
        engine = make_engine(tmp_path / "t.db")
        init_db(engine)
        self.factory = get_session_factory(engine)
        with self.factory() as s:
            m = Mission(name="m", research_question=question, keywords=list(keywords))
            s.add(m)
            s.commit()
            self.mission_id = m.id
        self.settings = Settings(_env_file=None, mock_mode=True,
                                 pdf_cache_dir=tmp_path / "pdfs", **settings)
        self.audit = AuditService(self.factory)
        self.gate = SafetyGate(self.settings, self.factory, self.audit)
        self.provider = provider or SmartProvider()
        self.router = LLMRouter(self.gate, self.audit, local=self.provider)
        self.network = network or Network()
        self.feed_calls: list[str] = []

        outcomes = list(feed) if isinstance(feed, list) else [feed or read_fixture(ARXIV / "normal.xml")]

        def fetch(url):
            self.feed_calls.append(url)
            item = outcomes.pop(0) if len(outcomes) > 1 else outcomes[0]
            if isinstance(item, Exception):
                raise item
            if isinstance(item, FetchResult):
                return item
            return FetchResult(200, item, size_bytes=len(item))

        self.client = ArxivClient(self.gate, fetch=fetch, sleep=lambda s: None)
        real_client = httpx.Client
        net = self.network

        def fake_client(*args, **kwargs):
            kwargs["transport"] = httpx.MockTransport(net.handler)
            return real_client(*args, **kwargs)

        monkeypatch.setattr(httpx, "Client", fake_client)

    def build(self):
        return build_orchestrator(self.settings, session_factory=self.factory,
                                  arxiv_client=self.client, router=self.router)

    def run_to_end(self, orch=None) -> int:
        orch = orch or self.build()

        async def go():
            run_id = orch.launch(self.mission_id)
            await asyncio.gather(*orch.kill_switch._tasks[run_id], return_exceptions=True)
            return run_id

        return asyncio.run(go())

    # ---------- inspection ----------

    def run_row(self, run_id) -> ResearchRun:
        with self.factory() as s:
            return s.get(ResearchRun, run_id)

    def papers(self) -> list[Paper]:
        with self.factory() as s:
            return list(s.scalars(select(Paper).order_by(Paper.id)))

    def analyses(self) -> list[PaperAnalysis]:
        with self.factory() as s:
            return list(s.scalars(select(PaperAnalysis)))

    def events(self, run_id, kind=None):
        ev = self.audit.list_events(run_id)
        return [e for e in ev if kind is None or e.event_type == kind]
