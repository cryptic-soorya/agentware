from sqlalchemy import select

from app.agent.audit import AuditService
from app.agent.recovery import REASON, sweep_orphaned_runs
from app.db.models import Mission, ResearchRun, RunEvent
from app.db.session import get_session_factory, init_db, make_engine


def _setup(tmp_path, statuses):
    engine = make_engine(tmp_path / "t.db")
    init_db(engine)
    factory = get_session_factory(engine)
    with factory() as s:
        m = Mission(name="m", research_question="q")
        s.add(m)
        s.commit()
        runs = [ResearchRun(mission_id=m.id, status=st) for st in statuses]
        s.add_all(runs)
        s.commit()
        ids = [r.id for r in runs]
    return factory, AuditService(factory), ids


def test_sweep_closes_only_unfinished_runs(tmp_path):
    factory, audit, ids = _setup(tmp_path, ["CLAIMS", "COMPLETE", "STOPPED", "IDLE"])
    closed = sweep_orphaned_runs(factory, audit)
    assert sorted(closed) == [ids[0], ids[3]]
    with factory() as s:
        status = {r.id: (r.status, r.finished_at) for r in s.scalars(select(ResearchRun))}
        assert status[ids[0]][0] == "FAILED" and status[ids[0]][1] is not None
        assert status[ids[1]][0] == "COMPLETE"  # finished history untouched
        assert status[ids[2]][0] == "STOPPED"
        msgs = [e.message for e in s.scalars(select(RunEvent).where(RunEvent.run_id == ids[0]))]
        assert REASON in msgs  # visible in the audit trail


def test_sweep_is_idempotent(tmp_path):
    factory, audit, _ = _setup(tmp_path, ["ANALYZE"])
    assert len(sweep_orphaned_runs(factory, audit)) == 1
    assert sweep_orphaned_runs(factory, audit) == []
