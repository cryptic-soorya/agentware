"""Store new papers, skipping ones we already have.

Why: the DB unique constraint (source, external_id) is the final guard, but we
check first so counts are accurate and one duplicate never aborts the batch.
Re-running with the same input adds nothing (idempotent stage).
"""

from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import Paper
from app.sources.schema import NormalizedPaper


@dataclass
class DedupResult:
    new: int = 0
    duplicates: int = 0
    new_ids: list[int] = field(default_factory=list)


def _existing_ids(session: Session, papers: list[NormalizedPaper]) -> set[tuple[str, str]]:
    ids = {p.external_id for p in papers}
    if not ids:
        return set()
    rows = session.execute(
        select(Paper.source, Paper.external_id).where(Paper.external_id.in_(ids))
    )
    return {(s, e) for s, e in rows}


def _to_row(p: NormalizedPaper, mission_id: int | None) -> Paper:
    return Paper(
        mission_id=mission_id,
        external_id=p.external_id, source=p.source, doi=p.doi, title=p.title,
        abstract=p.abstract, authors=p.authors, publication_date=p.publication_date,
        pdf_url=p.pdf_url,
    )


def store_new_papers(
    session: Session, papers: list[NormalizedPaper], mission_id: int | None = None
) -> DedupResult:
    result = DedupResult()
    seen = _existing_ids(session, papers)
    for p in papers:
        key = (p.source, p.external_id)
        if key in seen:  # in the DB already, or earlier in this same batch
            result.duplicates += 1
            continue
        seen.add(key)
        row = _to_row(p, mission_id)
        try:
            with session.begin_nested():  # a race loses only this row
                session.add(row)
                session.flush()
        except IntegrityError:
            result.duplicates += 1
            continue
        result.new += 1
        result.new_ids.append(row.id)
    session.commit()
    return result
