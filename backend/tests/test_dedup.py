from sqlalchemy import func, select

from app.db.models import Paper
from app.db.session import get_session_factory, init_db, make_engine
from app.sources.dedup import store_new_papers
from app.sources.schema import NormalizedPaper


def session(tmp_path):
    engine = make_engine(tmp_path / "d.db")
    init_db(engine)
    return get_session_factory(engine)()


def paper(i: str, source: str = "arxiv") -> NormalizedPaper:
    return NormalizedPaper(external_id=i, source=source, title=f"T {i}", authors=["A"])


def count(s) -> int:
    return s.scalar(select(func.count()).select_from(Paper))


def test_inserts_new(tmp_path):
    with session(tmp_path) as s:
        r = store_new_papers(s, [paper("1"), paper("2")])
        assert (r.new, r.duplicates, len(r.new_ids)) == (2, 0, 2)
        assert count(s) == 2


def test_batch_internal_duplicates(tmp_path):
    with session(tmp_path) as s:
        r = store_new_papers(s, [paper("1"), paper("1"), paper("2")])
        assert (r.new, r.duplicates) == (2, 1)
        assert count(s) == 2


def test_idempotent_rerun(tmp_path):
    with session(tmp_path) as s:
        batch = [paper("1"), paper("2")]
        store_new_papers(s, batch)
        r = store_new_papers(s, batch)
        assert (r.new, r.duplicates, r.new_ids) == (0, 2, [])
        assert count(s) == 2


def test_same_id_different_source_is_not_duplicate(tmp_path):
    with session(tmp_path) as s:
        r = store_new_papers(s, [paper("1"), paper("1", source="other")])
        assert r.new == 2


def test_empty_batch(tmp_path):
    with session(tmp_path) as s:
        assert store_new_papers(s, []).new == 0


def test_fields_stored(tmp_path):
    with session(tmp_path) as s:
        store_new_papers(s, [paper("1")])
        row = s.scalar(select(Paper))
        assert row.title == "T 1" and row.authors == ["A"] and row.stage == "DISCOVERED"
