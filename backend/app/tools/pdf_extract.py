"""pdf_extract tool: turn a cached PDF into plain text, bounded and gated.

Design notes, the "why":
- A PDF is untrusted input (rule 2) and parsers are a classic attack surface, so
  this tool only READS text. It never runs scripts, opens attachments or follows
  links. Anything the PDF "says" is just text that later gets fenced as data.
- Authorized by the gate first (rule 1), and the stop flag is re-checked between
  pages. Extraction is CPU work inside a worker thread that cannot be cancelled
  mid-call, so a per-page check is how a kill switch reaches a long document.
- Bounded (rule 6): at most `max_pdf_pages` pages and `max_extracted_chars`
  characters. When a cap cuts the text short, `truncated` is True so the stage
  can record it; we never hide that part of the paper was not read.
- Failures are specific errors, never a crash for the whole run (rule 3):
  broken file, encrypted file, or a PDF with no text layer (a scan). The caller
  falls back to the abstract and marks the analysis `abstract_only`.
- The text is NOT normalised beyond removing NUL characters. Rule 4 verifies
  evidence by string match against this text, so the verifier and the extractor
  must agree on one canonical form; that is decided in the evidence step.
"""

import logging
from dataclasses import dataclass
from pathlib import Path

from pypdf import PdfReader
from pypdf.errors import PyPdfError

from app.agent.safety_gate import SafetyGate
from app.config import get_settings

TOOL_NAME = "pdf_extract"
PAGE_SEPARATOR = "\n\n"

# pypdf logs a warning for every oddity in a malformed file. Hostile or just
# messy PDFs would flood the process log; real failures are raised and audited.
logging.getLogger("pypdf").setLevel(logging.ERROR)


class PdfExtractError(Exception):
    """The PDF could not be turned into usable text. Not a gate refusal."""


@dataclass(frozen=True)
class ExtractedText:
    text: str
    pages_total: int
    pages_read: int
    truncated: bool  # a page or character cap stopped the read early
    pages_failed: int = 0  # pages the parser could not read (skipped, not hidden)

    @property
    def chars(self) -> int:
        return len(self.text)


class PdfExtractor:
    def __init__(
        self, gate: SafetyGate, max_pages: int | None = None, max_chars: int | None = None
    ):
        s = get_settings()
        self._gate = gate
        self._max_pages = max_pages if max_pages is not None else s.max_pdf_pages
        self._max_chars = max_chars if max_chars is not None else s.max_extracted_chars

    def extract(self, run_id: int, path: Path) -> ExtractedText:
        # Authorize BEFORE reading anything (rule 1). No URL: this is a local file.
        self._gate.authorize_tool(run_id, TOOL_NAME, None, summary="PDF text extraction")
        reader = self._open(path)
        pages_total = len(reader.pages)
        limit = min(pages_total, self._max_pages)

        parts: list[str] = []
        chars = 0
        pages_read = 0
        pages_failed = 0
        truncated = pages_total > limit
        for index in range(limit):
            # A stop or expired budget must reach a long document (GateBlocked
            # propagates untouched).
            self._gate.check_run_active(run_id)
            page_text = self._page_text(reader, index)
            if page_text is None:
                pages_failed += 1
                page_text = ""
            room = self._max_chars - chars
            if len(page_text) > room:
                parts.append(page_text[:room])
                chars += room
                pages_read += 1
                truncated = True
                break
            parts.append(page_text)
            chars += len(page_text)
            pages_read += 1
            if chars >= self._max_chars and index + 1 < limit:
                truncated = True
                break

        text = PAGE_SEPARATOR.join(p for p in parts if p).strip()
        if not text:
            raise PdfExtractError("no extractable text (possibly a scanned PDF)")
        return ExtractedText(text, pages_total, pages_read, truncated, pages_failed)

    @staticmethod
    def _open(path: Path) -> PdfReader:
        try:
            reader = PdfReader(str(path))
            if reader.is_encrypted:
                # We do not try passwords: an encrypted paper is simply unreadable.
                raise PdfExtractError("PDF is encrypted")
            len(reader.pages)  # force the page tree to parse so a broken file fails here
            return reader
        except PdfExtractError:
            raise
        except (PyPdfError, OSError, ValueError, KeyError, RecursionError) as exc:
            raise PdfExtractError(f"cannot read PDF: {type(exc).__name__}") from exc

    @staticmethod
    def _page_text(reader: PdfReader, index: int) -> str | None:
        try:
            text = reader.pages[index].extract_text() or ""
        except (PyPdfError, ValueError, KeyError, RecursionError, IndexError):
            # One bad page must not lose the other pages: skip it, and the
            # caller counts it in `pages_failed` so it is audited, not hidden.
            return None
        return text.replace("\x00", "")
