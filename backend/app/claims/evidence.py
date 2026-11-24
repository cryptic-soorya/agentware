"""Evidence verifier (rule 4): is this quoted excerpt really in the paper?

Design notes, the "why":
- A model may only claim "the paper says X" if X can be found in the paper's text.
  This module is that check. It is plain string matching on purpose: no model, no
  fuzzy score, so a paraphrase or an invented quote can never pass as evidence.
- PDF text is laid out for the eye (line-break hyphens, ligatures, curly quotes,
  odd spacing) while a model quotes cleanly. So BOTH sides go through the same
  `normalize_for_match` before comparing. The stored text file is never changed.
- When it cannot decide, it says UNVERIFIED. Failing safe costs us a real quote
  now and then; failing open would put a made-up quote in the brief.
- Pure functions, no I/O, no model calls, so this module needs no safety gate.
"""

import re
import unicodedata
from dataclasses import dataclass
from enum import StrEnum

# Decided with Soorya on 2026-11-24. Below this a quote like "the model" would
# match almost any paper and prove nothing.
MIN_EXCERPT_CHARS = 20

# Characters that PDF text and model output spell differently but mean the same.
_PUNCT_MAP = str.maketrans(
    {
        "‘": "'",
        "’": "'",
        "“": '"',
        "”": '"',
        "‐": "-",
        "‑": "-",
        "‒": "-",
        "–": "-",
        "—": "-",
        "−": "-",
        "­": "",  # soft hyphen: invisible, only marks a possible break
    }
)

# "evalu-\nation": a word split by a hyphen at the end of a line.
_LINE_BREAK_HYPHEN = re.compile(r"(?<=\w)-[ \t]*\n[ \t]*(?=\w)")
_WHITESPACE = re.compile(r"\s+")


class VerificationStatus(StrEnum):
    VERIFIED = "VERIFIED"
    UNVERIFIED = "UNVERIFIED"


class Reason(StrEnum):
    FOUND = "found"
    NOT_FOUND = "not_found"
    TOO_SHORT = "too_short"
    NO_TEXT = "no_text"


class Source(StrEnum):
    """Which text the excerpt was checked against; the brief must show this."""

    FULL_TEXT = "full_text"
    ABSTRACT = "abstract"


@dataclass(frozen=True)
class VerificationResult:
    status: VerificationStatus
    reason: Reason
    source: Source


def normalize_for_match(text: str, *, keep_break_hyphens: bool = False) -> str:
    """Reduce text to a comparable form: NFKC, plain punctuation, one-space gaps.

    `keep_break_hyphens` picks how a hyphen at a line end is read. A broken word
    ("evalu-\\nation") needs it dropped; a real compound ("state-\\nof-the-art")
    needs it kept. We cannot tell which from the text alone, so the caller tries
    both readings.
    """
    text = unicodedata.normalize("NFKC", text).translate(_PUNCT_MAP)
    replacement = "-" if keep_break_hyphens else ""
    text = _LINE_BREAK_HYPHEN.sub(replacement, text)
    return _WHITESPACE.sub(" ", text).strip().casefold()


def verify_excerpt(excerpt: str, paper_text: str | None, *, source: Source) -> VerificationResult:
    """Return VERIFIED only if the excerpt is a substring of the paper text."""

    def result(status: VerificationStatus, reason: Reason) -> VerificationResult:
        return VerificationResult(status, reason, source)

    if not paper_text or not paper_text.strip():
        return result(VerificationStatus.UNVERIFIED, Reason.NO_TEXT)

    # Length is judged after normalising, so padding with spaces cannot cheat it.
    if len(normalize_for_match(excerpt)) < MIN_EXCERPT_CHARS:
        return result(VerificationStatus.UNVERIFIED, Reason.TOO_SHORT)

    for keep in (False, True):
        needle = normalize_for_match(excerpt, keep_break_hyphens=keep)
        haystack = normalize_for_match(paper_text, keep_break_hyphens=keep)
        if needle in haystack:
            return result(VerificationStatus.VERIFIED, Reason.FOUND)
    return result(VerificationStatus.UNVERIFIED, Reason.NOT_FOUND)
