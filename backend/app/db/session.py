"""Engine and session setup for SQLite.

Why the pragmas matter:
- WAL lets readers (the live UI polling) run while a writer (the agent) writes,
  which avoids most "database is locked" errors.
- foreign_keys=ON: SQLite ignores foreign keys unless asked, per connection.
- busy_timeout makes a blocked writer wait briefly instead of failing at once.
"""

from pathlib import Path

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings
from app.db.models import Base


def make_engine(db_path: Path) -> Engine:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(f"sqlite:///{db_path}")

    @event.listens_for(engine, "connect")
    def _set_pragmas(dbapi_conn, _record) -> None:  # pragmas are per-connection
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA foreign_keys=ON")
        cur.execute("PRAGMA busy_timeout=5000")
        cur.close()

    return engine


def init_db(engine: Engine) -> None:
    """Create missing tables. Safe to call repeatedly (idempotent).

    Deliberately create_all, not Alembic: for an 8-day build the schema is
    created fresh. Revisit only if a schema change must preserve old data.
    """
    Base.metadata.create_all(engine)
    _add_missing_columns(engine)


def _add_missing_columns(engine: Engine) -> None:
    """create_all never alters existing tables, so add papers.mission_id to
    databases created before it existed. Additive and idempotent only."""
    with engine.begin() as conn:
        cols = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(papers)")}
        if "mission_id" not in cols:
            conn.exec_driver_sql("ALTER TABLE papers ADD COLUMN mission_id INTEGER REFERENCES missions(id)")


def get_session_factory(engine: Engine | None = None) -> sessionmaker[Session]:
    engine = engine or make_engine(get_settings().database_path)
    return sessionmaker(engine, expire_on_commit=False)
