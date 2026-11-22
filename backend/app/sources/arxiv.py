"""arXiv adapter: URL builder, Atom parser and a gated, retrying client.

Design notes, the "why":
- External ids are stored WITHOUT the version suffix (2401.00001, not
  2401.00001v2). A new version of a paper is the same paper; keeping "v2" would
  make the dedup unique constraint treat each revision as a new paper.
- Feed text is untrusted data (rule 2). We only extract fields; abstracts are
  passed through unmodified apart from whitespace normalisation.
- Every fetch is authorized by the SafetyGate first (rule 1). GateBlocked is
  never caught here, so a stop/budget/domain refusal always reaches the caller.
- The network is reached only through an injected `fetch` callable, so tests
  never touch it. `default_fetch` is the one real implementation.
"""

import re
import time
import xml.etree.ElementTree as ET
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from urllib.parse import urlencode

import httpx
from defusedxml import ElementTree as defused_et
from defusedxml.common import DefusedXmlException

from app.agent.safety_gate import SafetyGate
from app.config import get_settings
from app.sources.schema import NormalizedPaper

API_URL = "https://export.arxiv.org/api/query"
TOOL_NAME = "arxiv_search"
DEFAULT_TIMEOUT_S = 20.0
MAX_PAGE_SIZE = 50  # our own cap (rule 6), not a claim about arXiv's limits

_ATOM = "{http://www.w3.org/2005/Atom}"
_ARXIV = "{http://arxiv.org/schemas/atom}"
_VERSION = re.compile(r"v\d+$")
_ID_PREFIX = re.compile(r"^https?://arxiv\.org/abs/")


# ---------- errors ----------

class ArxivError(Exception):
    """Base class for adapter failures (not gate refusals)."""


class FeedParseError(ArxivError):
    """The whole response was not a usable Atom feed."""


class FeedTooLargeError(ArxivError):
    """The response body went past the feed size cap (rule 6)."""


class ArxivTimeoutError(ArxivError):
    """The request timed out."""


class ArxivHTTPError(ArxivError):
    def __init__(self, status: int):
        super().__init__(f"arXiv returned HTTP {status}")
        self.status = status


# ---------- query URL ----------

def build_query_url(
    query: str,
    start: int = 0,
    max_results: int = 10,
    sort_by: str = "submittedDate",
    sort_order: str = "descending",
) -> str:
    """Build the https query URL. urlencode escapes the user's query text, so
    keywords can never inject extra parameters or change the host."""
    if not query.strip():
        raise ValueError("query must not be empty")
    if start < 0 or not 1 <= max_results <= MAX_PAGE_SIZE:
        raise ValueError("start must be >= 0 and max_results within 1..MAX_PAGE_SIZE")
    params = {
        "search_query": query,
        "start": start,
        "max_results": max_results,
        "sortBy": sort_by,
        "sortOrder": sort_order,
    }
    return f"{API_URL}?{urlencode(params)}"


# ---------- parsing ----------

@dataclass
class ParseResult:
    papers: list[NormalizedPaper] = field(default_factory=list)
    skipped: int = 0  # malformed entries; callers must audit this


def _text(el: ET.Element, tag: str) -> str | None:
    child = el.find(tag)
    return child.text if child is not None and child.text else None


def _parse_date(raw: str | None) -> date | None:
    if not raw:
        return None
    try:
        return date.fromisoformat(raw[:10])
    except ValueError:
        return None  # a bad date should not cost us the paper


def _external_id(raw: str) -> str:
    # Real feeds give http://arxiv.org/abs/2401.00001v2 or the old style
    # http://arxiv.org/abs/cond-mat/0011267v1 (the slash is part of the id).
    return _VERSION.sub("", _ID_PREFIX.sub("", raw.strip()))


def _pdf_url(entry: ET.Element) -> str | None:
    for link in entry.findall(f"{_ATOM}link"):
        if link.get("title") == "pdf" or link.get("type") == "application/pdf":
            return link.get("href")
    return None


def _parse_entry(entry: ET.Element) -> NormalizedPaper:
    """Raises on a missing id/title; the caller counts that as a skip."""
    raw_id = _text(entry, f"{_ATOM}id")
    if raw_id is None:
        raise ValueError("entry has no id")
    authors = [n.text for a in entry.findall(f"{_ATOM}author")
               if (n := a.find(f"{_ATOM}name")) is not None and n.text]
    return NormalizedPaper(
        external_id=_external_id(raw_id),
        title=_text(entry, f"{_ATOM}title") or "",
        abstract=_text(entry, f"{_ATOM}summary"),
        doi=_text(entry, f"{_ARXIV}doi"),
        authors=authors,
        publication_date=_parse_date(_text(entry, f"{_ATOM}published")),
        pdf_url=_pdf_url(entry),
    )


def parse_feed_detailed(xml_text: str) -> ParseResult:
    # Stdlib ElementTree expands entities (billion-laughs, external entities).
    # defusedxml refuses them inside the parser itself, which is sturdier than
    # string-matching the raw text. An Atom feed never needs a DTD, so
    # forbid_dtd rejects any DOCTYPE outright.
    try:
        root = defused_et.fromstring(xml_text, forbid_dtd=True)
    except DefusedXmlException as exc:
        raise FeedParseError(f"feed uses forbidden XML features; refusing to parse: {exc}") from exc
    except ET.ParseError as exc:
        raise FeedParseError(f"feed is not valid XML: {exc}") from exc
    result = ParseResult()
    for entry in root.findall(f"{_ATOM}entry"):
        try:
            result.papers.append(_parse_entry(entry))
        except ValueError:  # pydantic's ValidationError is a ValueError
            result.skipped += 1
    return result


def parse_feed(xml_text: str) -> list[NormalizedPaper]:
    """Convenience wrapper that drops the skipped count."""
    return parse_feed_detailed(xml_text).papers


# ---------- client ----------

@dataclass
class FetchResult:
    status: int
    body: str
    size_bytes: int = 0  # so the caller can audit real sizes and tune the cap


class FetchTimeout(Exception):
    """Raised by a fetcher when the request timed out."""


Fetcher = Callable[[str], FetchResult]


def fetch_capped(client: httpx.Client, url: str, max_bytes: int) -> FetchResult:
    """Stream the body and stop as soon as it passes max_bytes (rule 6).

    Streaming matters: client.get() would download the whole body before we
    could look at its size. Taking one byte past the limit is enough to know
    it is too big, so we never hold more than max_bytes + one chunk."""
    try:
        with client.stream("GET", url) as resp:
            declared = resp.headers.get("content-length")
            if declared and declared.isdigit() and int(declared) > max_bytes:
                raise FeedTooLargeError(f"declared {declared} bytes exceeds cap {max_bytes}")
            chunks: list[bytes] = []
            total = 0
            for chunk in resp.iter_bytes():
                total += len(chunk)
                if total > max_bytes:
                    raise FeedTooLargeError(f"body exceeds cap of {max_bytes} bytes")
                chunks.append(chunk)
            body = b"".join(chunks).decode(resp.encoding or "utf-8", errors="replace")
            return FetchResult(status=resp.status_code, body=body, size_bytes=total)
    except httpx.TimeoutException as exc:
        raise FetchTimeout(str(exc)) from exc


def default_fetch(url: str) -> FetchResult:
    """The only real network code. Redirects are off so a response cannot
    bounce us to a host the gate never approved."""
    with httpx.Client(timeout=DEFAULT_TIMEOUT_S, follow_redirects=False,
                      headers={"User-Agent": "synapse-research-agent"}) as client:
        return fetch_capped(client, url, get_settings().max_feed_bytes)


def _retryable(status: int) -> bool:
    return status == 429 or 500 <= status < 600


class ArxivClient:
    def __init__(
        self,
        gate: SafetyGate,
        fetch: Fetcher = default_fetch,
        sleep: Callable[[float], None] = time.sleep,
        backoff_base_s: float = 1.0,
    ):
        self._gate = gate
        self._fetch = fetch
        self._sleep = sleep
        self._backoff = backoff_base_s

    def search(
        self, run_id: int, query: str, start: int = 0, max_results: int = 10
    ) -> ParseResult:
        url = build_query_url(query, start, max_results)
        # Authorize BEFORE any fetch (rule 1). Not wrapped in try: GateBlocked
        # must propagate untouched.
        self._gate.authorize_tool(run_id, TOOL_NAME, url, summary=f"arXiv search start={start}")
        return parse_feed_detailed(self._fetch_with_retries(run_id, url))

    def _fetch_with_retries(self, run_id: int, url: str) -> str:
        attempt = 0
        while True:
            try:
                result = self._fetch(url)
            except FetchTimeout as exc:
                raise ArxivTimeoutError("arXiv request timed out") from exc
            if result.status == 200:
                return result.body
            if not _retryable(result.status):
                raise ArxivHTTPError(result.status)
            attempt += 1
            # The gate enforces the retry cap and the stop flag. When it
            # refuses (GateBlocked), that is the visible, audited failure.
            self._gate.authorize_retry(run_id, TOOL_NAME, attempt)
            self._sleep(self._backoff * 2 ** (attempt - 1))
