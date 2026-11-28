"""Composition root: the one place that knows how the real pieces fit together.

Why a separate file: the orchestrator only runs injected stages and the stages
only know their own collaborators (CLAUDE.md: the orchestrator never knows
source details). Something has to build the audit service, gate, router and
tools and hand them to the right stages. Keeping that wiring here means no
stage ever constructs its own gate or client, so no code path can reach a
tool or model around `safety_gate` (rule 1).

Why everything is injectable: tests (and mock mode) pass in a temp DB, a fake
arXiv client and a mock router, so the whole pipeline can run offline with no
API key (CLAUDE.md: keep demo and mock mode working at all times).
"""

from sqlalchemy.orm import Session, sessionmaker

from app.agent.audit import AuditService
from app.agent.kill_switch import KillSwitch
from app.agent.orchestrator import Orchestrator, StageFn
from app.agent.safety_gate import SafetyGate
from app.agent.stages.analyze import make_analyze_stage
from app.agent.stages.brief import make_brief_stage
from app.agent.stages.claims import make_claims_stage
from app.agent.stages.compare import make_compare_stage
from app.agent.stages.discovery import make_discovery_stages
from app.agent.stages.evaluate import make_evaluate_stage
from app.agent.stages.fulltext import make_fulltext_stages
from app.agent.state import RunState
from app.config import Settings
from app.db.session import get_session_factory, init_db, make_engine
from app.llm.router import LLMRouter, build_router
from app.sources.arxiv import ArxivClient, default_fetch
from app.sources.offline import offline_fetch
from app.tools.pdf_download import PdfDownloader
from app.tools.pdf_extract import PdfExtractor


def _merge_stages(*parts: dict[RunState, StageFn]) -> dict[RunState, StageFn]:
    """Combine stage dicts, refusing silent overwrites.

    Two factories claiming the same state would mean one stage quietly never
    runs, which is exactly the kind of silent failure rule 11 forbids."""
    merged: dict[RunState, StageFn] = {}
    for part in parts:
        for state, fn in part.items():
            if state in merged:
                raise ValueError(f"two stage factories both define {state.value}")
            merged[state] = fn
    return merged


def build_orchestrator(
    settings: Settings,
    *,
    session_factory: sessionmaker[Session] | None = None,
    arxiv_client: ArxivClient | None = None,
    router: LLMRouter | None = None,
) -> Orchestrator:
    """Build an Orchestrator wired with every real stage.

    Anything not injected is built from `settings`. Mock mode (the default)
    needs no key and no network model, because `build_router` picks the mock
    provider.
    """
    if session_factory is None:
        engine = make_engine(settings.database_path)
        init_db(engine)  # idempotent, so safe on every start
        session_factory = get_session_factory(engine)

    # The Gemini key is passed so the audit service can redact it (rule 9).
    audit = AuditService(session_factory, secrets=[settings.gemini_api_key])
    gate = SafetyGate(settings, session_factory, audit)
    kill_switch = KillSwitch(session_factory, audit)

    router = router or build_router(gate, audit, settings)
    if arxiv_client is None:
        # Mock mode must run with no network (CLAUDE.md), so it reads the bundled
        # feed. The client, gate and audit are the same as for real data.
        fetch = offline_fetch if settings.mock_mode else default_fetch
        arxiv_client = ArxivClient(gate, fetch=fetch)
    downloader = PdfDownloader(gate, cache_dir=settings.pdf_cache_dir)
    extractor = PdfExtractor(
        gate, max_pages=settings.max_pdf_pages, max_chars=settings.max_extracted_chars
    )

    stages = _merge_stages(
        make_discovery_stages(arxiv_client, settings),
        make_evaluate_stage(router, settings),
        make_fulltext_stages(downloader, extractor, settings),
        make_analyze_stage(router, settings),
        {RunState.CLAIMS: make_claims_stage(router, settings)},
        make_compare_stage(router, settings),
        make_brief_stage(router),
    )
    return Orchestrator(
        session_factory=session_factory,
        gate=gate,
        audit=audit,
        kill_switch=kill_switch,
        stages=stages,
    )
