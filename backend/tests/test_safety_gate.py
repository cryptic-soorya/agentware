from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import update

from app.agent.audit import AuditService
from app.agent.safety_gate import BlockCode, GateBlocked, SafetyGate
from app.config import Settings
from app.db.models import Mission, ResearchRun
from app.db.session import get_session_factory, init_db, make_engine

GOOD_URL = "https://export.arxiv.org/api/query?search_query=all:llm"
LLM_URL = "http://localhost:11434/api/chat"


def build(tmp_path, **overrides):
    engine = make_engine(tmp_path / "t.db")
    init_db(engine)
    factory = get_session_factory(engine)
    with factory() as s:
        m = Mission(name="m", research_question="q")
        s.add(m)
        s.commit()
        run = ResearchRun(mission_id=m.id, status="DISCOVER")
        s.add(run)
        s.commit()
        run_id = run.id
    audit = AuditService(factory)
    settings = Settings(_env_file=None, **overrides)
    return SafetyGate(settings, factory, audit), audit, factory, run_id


@pytest.fixture
def env(tmp_path):
    return build(tmp_path)


def blocked_code(fn, *args, **kwargs) -> BlockCode:
    with pytest.raises(GateBlocked) as exc:
        fn(*args, **kwargs)
    return exc.value.code


def test_allowed_tool_passes_and_is_audited(env):
    gate, audit, _, run_id = env
    gate.authorize_tool(run_id, "arxiv_search", GOOD_URL, summary="search llm")
    ev = audit.list_events(run_id)
    assert [(e.event_type, e.status, e.tool_name) for e in ev] == [
        ("TOOL_CALL", "allowed", "arxiv_search")
    ]


@pytest.mark.parametrize(
    "tool", ["send_email", "shell", "run_python", "ARXIV_SEARCH", "", "arxiv_search; rm -rf /"]
)
def test_unlisted_tools_blocked_and_audited(env, tool):
    gate, audit, _, run_id = env
    assert blocked_code(gate.authorize_tool, run_id, tool) == BlockCode.TOOL_NOT_ALLOWED
    e = audit.list_events(run_id)[-1]
    assert e.event_type == "GATE_BLOCK" and e.metadata_json["code"] == "TOOL_NOT_ALLOWED"


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.com/paper.pdf",
        "https://arxiv.org.evil.com/pdf/1.pdf",  # lookalike suffix
        "https://evil.com/arxiv.org",  # allowed name only in the path
        "https://arxiv.org@evil.com/x",  # userinfo trick
        "http://arxiv.org/pdf/1.pdf",  # not https
        "https://arxiv.org:8443/x",  # odd port
        "https://arxiv.org:notaport/x",  # malformed port
        "ftp://arxiv.org/x",
        "file:///etc/passwd",
        "javascript:alert(1)",
        "//arxiv.org/x",  # no scheme
        "not a url",
    ],
)
def test_hostile_urls_blocked(env, url):
    gate, _, _, run_id = env
    assert blocked_code(gate.authorize_tool, run_id, "pdf_download", url) == BlockCode.DOMAIN_NOT_ALLOWED


@pytest.mark.parametrize("url", ["https://arxiv.org/pdf/2401.00001", "https://EXPORT.arxiv.org/api/query"])
def test_allowlisted_hosts_pass(env, url):
    gate, _, _, run_id = env
    gate.authorize_tool(run_id, "pdf_download", url)


def test_stop_flag_blocks_everything(env):
    gate, audit, factory, run_id = env
    with factory() as s:
        s.execute(update(ResearchRun).where(ResearchRun.id == run_id).values(stop_requested=True))
        s.commit()
    assert blocked_code(gate.authorize_tool, run_id, "arxiv_search", GOOD_URL) == BlockCode.STOPPED
    assert blocked_code(gate.authorize_llm, run_id, 10, endpoint=LLM_URL) == BlockCode.STOPPED
    assert blocked_code(gate.authorize_paper, run_id) == BlockCode.STOPPED
    assert all(e.event_type == "GATE_BLOCK" for e in audit.list_events(run_id))


@pytest.mark.parametrize("status", ["STOPPED", "COMPLETE", "FAILED"])
def test_terminal_run_blocked(env, status):
    gate, _, factory, run_id = env
    with factory() as s:
        s.execute(update(ResearchRun).where(ResearchRun.id == run_id).values(status=status))
        s.commit()
    assert blocked_code(gate.authorize_tool, run_id, "arxiv_search") == BlockCode.RUN_NOT_ACTIVE


def test_unknown_run_fails_closed(env):
    gate, _, _, _ = env
    assert blocked_code(gate.authorize_tool, 99999, "arxiv_search") == BlockCode.RUN_NOT_FOUND


def test_duration_cap(tmp_path):
    gate, _, factory, run_id = build(tmp_path, max_run_seconds=60)
    old = datetime.now(timezone.utc) - timedelta(seconds=120)
    with factory() as s:
        s.execute(update(ResearchRun).where(ResearchRun.id == run_id).values(started_at=old))
        s.commit()
    assert blocked_code(gate.authorize_tool, run_id, "arxiv_search") == BlockCode.DURATION_EXCEEDED


def test_llm_call_cap(tmp_path):
    gate, _, _, run_id = build(tmp_path, max_llm_calls_per_run=2)
    gate.authorize_llm(run_id, 1, endpoint=LLM_URL)
    gate.authorize_llm(run_id, 1, endpoint=LLM_URL)
    assert blocked_code(gate.authorize_llm, run_id, 1, endpoint=LLM_URL) == BlockCode.BUDGET_LLM_CALLS


def test_token_cap_blocks_and_does_not_reserve(tmp_path):
    gate, _, factory, run_id = build(tmp_path, max_tokens_per_run=100)
    gate.authorize_llm(run_id, 60, endpoint=LLM_URL)
    assert blocked_code(gate.authorize_llm, run_id, 60, endpoint=LLM_URL) == BlockCode.BUDGET_TOKENS
    with factory() as s:
        run = s.get(ResearchRun, run_id)
        assert (run.llm_calls, run.tokens_used) == (1, 60)  # failed reserve changed nothing


def test_settle_replaces_estimate_with_actual(tmp_path):
    gate, _, factory, run_id = build(tmp_path)
    gate.authorize_llm(run_id, 1000, endpoint=LLM_URL)
    gate.settle_llm(run_id, estimated_tokens=1000, actual_tokens=400)
    with factory() as s:
        assert s.get(ResearchRun, run_id).tokens_used == 400


def test_paper_cap(tmp_path):
    gate, _, _, run_id = build(tmp_path, max_papers_per_run=2)
    gate.authorize_paper(run_id)
    gate.authorize_paper(run_id)
    assert blocked_code(gate.authorize_paper, run_id) == BlockCode.BUDGET_PAPERS


def test_pdf_size_cap(tmp_path):
    gate, _, _, run_id = build(tmp_path, max_pdf_bytes=1000)
    gate.check_pdf_size(run_id, 1000)  # exactly at the cap is fine
    assert blocked_code(gate.check_pdf_size, run_id, 1001) == BlockCode.PDF_TOO_LARGE


def test_retry_cap(tmp_path):
    gate, _, _, run_id = build(tmp_path, max_retries=2)
    gate.authorize_retry(run_id, "arxiv_search", 1)
    gate.authorize_retry(run_id, "arxiv_search", 2)
    assert blocked_code(gate.authorize_retry, run_id, "arxiv_search", 3) == BlockCode.RETRIES_EXCEEDED


def test_zero_retries_blocks_first_retry(tmp_path):
    gate, _, _, run_id = build(tmp_path, max_retries=0)
    assert blocked_code(gate.authorize_retry, run_id, "arxiv_search", 1) == BlockCode.RETRIES_EXCEEDED


def test_audit_failure_blocks_the_action(env):
    """If the allow decision cannot be recorded, the action must not proceed."""
    gate, audit, _, run_id = env

    def broken(*a, **k):
        from app.agent.audit import AuditError
        raise AuditError("db down")

    audit.record = broken
    assert blocked_code(gate.authorize_tool, run_id, "arxiv_search", GOOD_URL) == BlockCode.AUDIT_UNAVAILABLE


# ---------- LLM endpoint allowlist (rule 8, amended) ----------

@pytest.mark.parametrize("url", [
    "http://localhost:11434/api/chat",                    # Ollama on this machine
    "http://127.0.0.1:11434/api/chat",
    "http://host.docker.internal:11434/api/chat",         # Ollama, seen from the container
    "https://generativelanguage.googleapis.com/v1beta/models/x:generateContent",
])
def test_allowed_llm_endpoints_pass(env, url):
    gate, _, _, run_id = env
    gate.authorize_llm(run_id, 1, endpoint=url)


@pytest.mark.parametrize("url", [
    "https://evil.com/v1/chat",
    "https://generativelanguage.googleapis.com.evil.com/x",   # lookalike suffix
    "https://evil.com/generativelanguage.googleapis.com",     # host only in the path
    "https://generativelanguage.googleapis.com@evil.com/x",   # userinfo trick
    "http://generativelanguage.googleapis.com/x",             # remote host over plain http
    "https://generativelanguage.googleapis.com:8443/x",       # remote host, odd port
    "https://export.arxiv.org/api/query",                     # arXiv is a tool host, not an LLM host
    "ftp://localhost/x",
    "not a url",
])
def test_disallowed_llm_endpoints_are_blocked_and_reserve_nothing(env, url):
    gate, audit, factory, run_id = env
    assert blocked_code(gate.authorize_llm, run_id, 1, endpoint=url) == BlockCode.LLM_ENDPOINT_NOT_ALLOWED
    with factory() as s:
        assert s.get(ResearchRun, run_id).llm_calls == 0  # refused before any budget was spent
    assert audit.list_events(run_id)[-1].event_type == "GATE_BLOCK"


def test_llm_host_gives_no_access_to_tools(env):
    gate, _, _, run_id = env
    assert blocked_code(gate.authorize_tool, run_id, "arxiv_search",
                        "https://generativelanguage.googleapis.com/x") == BlockCode.DOMAIN_NOT_ALLOWED
