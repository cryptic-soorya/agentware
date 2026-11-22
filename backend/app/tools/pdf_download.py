"""pdf_download tool: fetch one paper PDF into the local cache, safely.

Design notes, the "why":
- Authorized by the SafetyGate before any network call (rule 1). GateBlocked is
  never caught here, so a stop, budget or domain refusal always reaches the caller.
- Size is bounded while reading (rule 6): the body is streamed and abandoned as
  soon as it passes `max_pdf_bytes`. An over-cap size is reported to
  `gate.check_pdf_size`, so the refusal is audited like every other block.
- A PDF is untrusted data (rule 2). We only check the `%PDF-` magic bytes here,
  to catch HTML error pages saved as ".pdf"; we do NOT parse it. Parsing belongs
  to the extract step.
- The file name comes from an external id, which is external input. It is
  reduced to a safe character set and the final path is checked to be inside the
  cache folder, so an id like "../../x" cannot write elsewhere.
- Files are written to a temp name then renamed, so a crash never leaves a
  half-written file that a re-run would mistake for a finished download
  (idempotent, CLAUDE.md).
- The network is reached only through an injected `fetch` callable, so tests
  never touch it. Redirects are OFF in the real fetcher: a redirect could bounce
  us to a host the gate never approved.
"""

import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import httpx

from app.agent.safety_gate import SafetyGate
from app.config import get_settings

TOOL_NAME = "pdf_download"
DEFAULT_TIMEOUT_S = 30.0
_PDF_MAGIC = b"%PDF-"
_UNSAFE = re.compile(r"[^A-Za-z0-9._-]")


# ---------- errors (gate refusals are GateBlocked, not these) ----------

class PdfError(Exception):
    """Base class for download failures."""


class PdfUnavailableError(PdfError):
    """The paper has no PDF link."""


class PdfTimeoutError(PdfError):
    """The request timed out."""


class PdfHTTPError(PdfError):
    def __init__(self, status: int):
        super().__init__(f"HTTP {status}")
        self.status = status


class PdfInvalidError(PdfError):
    """The body is not a PDF (wrong magic bytes, or empty)."""


class PdfOverCap(Exception):
    """Raised by a fetcher when the body passes the cap. Carries the size seen."""

    def __init__(self, size_bytes: int):
        super().__init__(f"{size_bytes} bytes")
        self.size_bytes = size_bytes


class PdfFetchTimeout(Exception):
    """Raised by a fetcher when the request timed out."""


@dataclass
class PdfFetchResult:
    status: int
    body: bytes


Fetcher = Callable[[str], PdfFetchResult]


@dataclass(frozen=True)
class DownloadedPdf:
    path: Path
    size_bytes: int
    cached: bool  # True when an earlier download was reused (no network call)


# ---------- the one piece of real network code ----------

def fetch_pdf_capped(client: httpx.Client, url: str, max_bytes: int) -> PdfFetchResult:
    """Stream the body and stop once it passes max_bytes (same idea as the feed
    cap): client.get() would download everything before we could look at size."""
    try:
        with client.stream("GET", url) as resp:
            if resp.status_code != 200:
                return PdfFetchResult(resp.status_code, b"")  # never read an error body
            declared = resp.headers.get("content-length")
            if declared and declared.isdigit() and int(declared) > max_bytes:
                raise PdfOverCap(int(declared))
            chunks: list[bytes] = []
            total = 0
            for chunk in resp.iter_bytes():
                total += len(chunk)
                if total > max_bytes:
                    raise PdfOverCap(total)
                chunks.append(chunk)
            return PdfFetchResult(200, b"".join(chunks))
    except httpx.TimeoutException as exc:
        raise PdfFetchTimeout(str(exc)) from exc


def default_fetch(url: str) -> PdfFetchResult:
    with httpx.Client(timeout=DEFAULT_TIMEOUT_S, follow_redirects=False,
                      headers={"User-Agent": "synapse-research-agent"}) as client:
        return fetch_pdf_capped(client, url, get_settings().max_pdf_bytes)


def _retryable(status: int) -> bool:
    return status == 429 or 500 <= status < 600


def safe_pdf_path(cache_dir: Path, external_id: str) -> Path:
    """Map an external id to a file inside cache_dir, or raise PdfError."""
    name = _UNSAFE.sub("_", external_id).strip("._")
    if not name:
        raise PdfError("external id has no usable characters for a file name")
    root = cache_dir.resolve()
    path = (root / f"{name}.pdf").resolve()
    if path.parent != root:  # belt and braces on top of the character filter
        raise PdfError("resolved path escapes the cache folder")
    return path


class PdfDownloader:
    def __init__(
        self,
        gate: SafetyGate,
        cache_dir: Path | None = None,
        fetch: Fetcher = default_fetch,
        sleep: Callable[[float], None] = time.sleep,
        backoff_base_s: float = 1.0,
    ):
        self._gate = gate
        self._cache_dir = cache_dir if cache_dir is not None else get_settings().pdf_cache_dir
        self._fetch = fetch
        self._sleep = sleep
        self._backoff = backoff_base_s

    def download(self, run_id: int, external_id: str, pdf_url: str | None) -> DownloadedPdf:
        if not pdf_url:
            raise PdfUnavailableError("paper has no PDF url")
        path = safe_pdf_path(self._cache_dir, external_id)

        # Reuse a finished download: no tool call, so nothing to authorize.
        if path.is_file() and self._looks_like_pdf(path):
            return DownloadedPdf(path, path.stat().st_size, cached=True)

        # Authorize BEFORE any fetch (rule 1). Not wrapped in try: GateBlocked
        # must propagate untouched.
        self._gate.authorize_tool(run_id, TOOL_NAME, pdf_url, summary="PDF download")
        body = self._fetch_with_retries(run_id, pdf_url)
        if not body.startswith(_PDF_MAGIC):
            raise PdfInvalidError("body does not start with %PDF-")
        self._write_atomically(path, body)
        return DownloadedPdf(path, len(body), cached=False)

    def _fetch_with_retries(self, run_id: int, url: str) -> bytes:
        attempt = 0
        while True:
            try:
                result = self._fetch(url)
            except PdfFetchTimeout as exc:
                raise PdfTimeoutError("PDF request timed out") from exc
            except PdfOverCap as exc:
                # Routed through the gate so the refusal is audited (GateBlocked).
                self._gate.check_pdf_size(run_id, exc.size_bytes)
                raise PdfInvalidError("PDF over cap but gate did not block")  # unreachable
            if result.status == 200:
                # Re-check the real size: a custom fetcher may not enforce the cap.
                self._gate.check_pdf_size(run_id, len(result.body))
                return result.body
            if not _retryable(result.status):
                raise PdfHTTPError(result.status)
            attempt += 1
            # The gate enforces the retry cap and the stop flag.
            self._gate.authorize_retry(run_id, TOOL_NAME, attempt)
            self._sleep(self._backoff * 2 ** (attempt - 1))

    @staticmethod
    def _looks_like_pdf(path: Path) -> bool:
        with path.open("rb") as f:
            return f.read(len(_PDF_MAGIC)) == _PDF_MAGIC

    @staticmethod
    def _write_atomically(path: Path, body: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".pdf.part")
        tmp.write_bytes(body)
        tmp.replace(path)  # atomic on the same filesystem
