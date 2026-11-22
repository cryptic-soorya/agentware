from pathlib import Path

import pytest

from app.agent.audit import MAX_TEXT_CHARS, REDACTED, AuditError, AuditService, EventType
from app.db.models import Mission, ResearchRun
from app.db.session import get_session_factory, init_db, make_engine

APP_DIR = Path(__file__).resolve().parent.parent / "app"


@pytest.fixture
def ctx(tmp_path):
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
    return AuditService(factory, secrets=["my-super-secret-key"]), run_id, engine


def test_record_and_list_in_order(ctx):
    audit, run_id, _ = ctx
    audit.record(run_id, EventType.RUN_STARTED, message="go")
    audit.record(run_id, EventType.TOOL_CALL, tool_name="arxiv_search", status="ok", duration_ms=12)
    events = audit.list_events(run_id)
    assert [e.event_type for e in events] == ["RUN_STARTED", "TOOL_CALL"]
    assert events[1].tool_name == "arxiv_search" and events[1].duration_ms == 12


def test_configured_secret_redacted_in_message_and_nested_metadata(ctx):
    audit, run_id, _ = ctx
    audit.record(
        run_id,
        EventType.LLM_CALL,
        message="calling with my-super-secret-key now",
        metadata={"headers": {"auth": "my-super-secret-key"}, "list": ["x my-super-secret-key"]},
    )
    e = audit.list_events(run_id)[0]
    assert "my-super-secret-key" not in e.message
    assert e.metadata_json["headers"]["auth"] == REDACTED
    assert "my-super-secret-key" not in str(e.metadata_json)


@pytest.mark.parametrize(
    "leak", ["sk-abcdef123456789", "Bearer abcdefgh12345678", "api_key=hunter2hunter2"]
)
def test_secret_shaped_strings_redacted(ctx, leak):
    audit, run_id, _ = ctx
    audit.record(run_id, EventType.ERROR, message=f"failed: {leak}")
    assert leak not in audit.list_events(run_id)[0].message


def test_long_text_truncated(ctx):
    audit, run_id, _ = ctx
    audit.record(run_id, EventType.DECISION, message="a" * 5000)
    msg = audit.list_events(run_id)[0].message
    assert len(msg) < MAX_TEXT_CHARS + 50 and msg.endswith("[truncated]")


def test_failed_write_raises_audit_error(ctx):
    audit, _, _ = ctx
    with pytest.raises(AuditError):
        audit.record(99999, EventType.ERROR)  # no such run -> FK violation


def test_only_audit_service_creates_run_events():
    """Guard for the CLAUDE.md rule: nothing else may construct RunEvent."""
    offenders = [
        str(p.relative_to(APP_DIR))
        for p in APP_DIR.rglob("*.py")
        if p.name not in {"audit.py", "models.py"} and "RunEvent(" in p.read_text(encoding="utf-8")
    ]
    assert offenders == []
