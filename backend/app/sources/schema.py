"""The one normalized paper shape every source adapter must return.

Why: the orchestrator must never learn source details (CLAUDE.md). Anything
arXiv-specific (Atom namespaces, version suffixes) is resolved inside the
adapter, so adding another source later changes nothing downstream.
"""

import re
from datetime import date

from pydantic import BaseModel, field_validator

_WS = re.compile(r"\s+")


def normalize_ws(text: str) -> str:
    """Collapse runs of whitespace. Feeds hard-wrap titles and pad abstracts."""
    return _WS.sub(" ", text).strip()


class NormalizedPaper(BaseModel):
    external_id: str
    source: str = "arxiv"
    doi: str | None = None
    title: str
    abstract: str | None = None
    authors: list[str] = []
    publication_date: date | None = None
    pdf_url: str | None = None

    @field_validator("title", "external_id")
    @classmethod
    def _clean_required(cls, v: str) -> str:
        v = normalize_ws(v)
        if not v:
            raise ValueError("must not be empty")
        return v

    @field_validator("abstract", "doi")
    @classmethod
    def _clean_optional(cls, v: str | None) -> str | None:
        # Empty after cleaning means "missing", never an empty string.
        if v is None:
            return None
        return normalize_ws(v) or None

    @field_validator("authors")
    @classmethod
    def _clean_authors(cls, v: list[str]) -> list[str]:
        return [a for a in (normalize_ws(x) for x in v) if a]
