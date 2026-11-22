import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from app.db.models import Mission, Paper, ResearchRun
from app.db.session import get_session_factory, init_db, make_engine


@pytest.fixture
def engine(tmp_path):
    eng = make_engine(tmp_path / "test.db")
    init_db(eng)
    return eng


def test_all_tables_created(engine):
    expected = {
        "missions", "papers", "paper_analysis", "claims", "evidence",
        "claim_relations", "research_runs", "run_events", "briefs", "tasks",
    }
    assert expected <= set(inspect(engine).get_table_names())


def test_init_db_is_idempotent(engine):
    init_db(engine)  # second call must not fail or duplicate


def test_wal_and_foreign_keys_enabled(engine):
    with engine.connect() as conn:
        assert conn.execute(text("PRAGMA journal_mode")).scalar() == "wal"
        assert conn.execute(text("PRAGMA foreign_keys")).scalar() == 1


def test_duplicate_paper_rejected(engine):
    Session = get_session_factory(engine)
    with Session() as s:
        s.add(Paper(source="arxiv", external_id="2401.00001", title="A"))
        s.commit()
        s.add(Paper(source="arxiv", external_id="2401.00001", title="A again"))
        with pytest.raises(IntegrityError):
            s.commit()


def test_foreign_key_enforced(engine):
    Session = get_session_factory(engine)
    with Session() as s:
        s.add(ResearchRun(mission_id=999))  # no such mission
        with pytest.raises(IntegrityError):
            s.commit()


def test_defaults_for_safety_fields(engine):
    Session = get_session_factory(engine)
    with Session() as s:
        m = Mission(name="m", research_question="q")
        s.add(m)
        s.commit()
        run = ResearchRun(mission_id=m.id)
        s.add(run)
        s.commit()
        assert run.stop_requested is False
        assert run.status == "IDLE"
