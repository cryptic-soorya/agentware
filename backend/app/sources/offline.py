"""Offline arXiv fetcher for mock mode.

Why it exists: mock mode promises the repo runs with no key and no network
(CLAUDE.md), but discovery used to hit the real arXiv API, so a rate limit or
an outage broke the demo and a fresh-clone test. This returns a bundled
synthetic feed instead.

It plugs in as the `fetch` function of `ArxivClient`, so the safety gate, the
size cap, the parser and the audit trail run exactly as they do for real data.
Only the bytes come from disk instead of the network. The feed lives inside
the `app` package so the Docker image (which copies only `app/`) contains it.
"""

from pathlib import Path

from app.sources.arxiv import FetchResult

FEED_PATH = Path(__file__).with_name("offline_feed.xml")


def offline_fetch(url: str) -> FetchResult:
    body = FEED_PATH.read_text(encoding="utf-8")
    return FetchResult(status=200, body=body, size_bytes=len(body.encode("utf-8")))
