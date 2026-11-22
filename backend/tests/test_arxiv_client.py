from pathlib import Path

import pytest

from app.agent.safety_gate import BlockCode, GateBlocked
from app.sources.arxiv import (
    ArxivClient, ArxivHTTPError, ArxivTimeoutError, FetchResult, FetchTimeout,
)
from sqlalchemy import update
from app.db.models import ResearchRun
from test_safety_gate import build

BODY = (Path(__file__).resolve().parents[2] / "fixtures" / "arxiv" / "normal.xml").read_text()


class FakeFetcher:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.urls: list[str] = []

    def __call__(self, url):
        self.urls.append(url)
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def make(tmp_path, fetcher, **settings):
    gate, audit, factory, run_id = build(tmp_path, **settings)
    sleeps: list[float] = []
    client = ArxivClient(gate, fetch=fetcher, sleep=sleeps.append, backoff_base_s=1.0)
    return client, sleeps, run_id, factory


def ok():
    return FetchResult(200, BODY)


def test_success(tmp_path):
    f = FakeFetcher(ok())
    client, sleeps, run_id, _ = make(tmp_path, f)
    r = client.search(run_id, "graph")
    assert len(r.papers) == 3 and sleeps == [] and len(f.urls) == 1


def test_429_then_success_backs_off(tmp_path):
    f = FakeFetcher(FetchResult(429, ""), ok())
    client, sleeps, run_id, _ = make(tmp_path, f)
    assert len(client.search(run_id, "graph").papers) == 3
    assert len(f.urls) == 2 and sleeps == [1.0]


def test_exponential_backoff(tmp_path):
    f = FakeFetcher(FetchResult(500, ""), FetchResult(503, ""), ok())
    client, sleeps, run_id, _ = make(tmp_path, f, max_retries=2)
    client.search(run_id, "graph")
    assert sleeps == [1.0, 2.0]


def test_500_exhausts_retries_via_gate(tmp_path):
    f = FakeFetcher(*[FetchResult(500, "")] * 10)
    client, sleeps, run_id, _ = make(tmp_path, f, max_retries=2)
    with pytest.raises(GateBlocked) as exc:
        client.search(run_id, "graph")
    assert exc.value.code == BlockCode.RETRIES_EXCEEDED
    assert len(f.urls) == 3  # 1 try + exactly 2 retries


def test_non_retryable_status(tmp_path):
    f = FakeFetcher(FetchResult(404, ""))
    client, _, run_id, _ = make(tmp_path, f)
    with pytest.raises(ArxivHTTPError) as exc:
        client.search(run_id, "graph")
    assert exc.value.status == 404 and len(f.urls) == 1


def test_timeout_raises_clear_error_without_retry(tmp_path):
    f = FakeFetcher(FetchTimeout("slow"))
    client, sleeps, run_id, _ = make(tmp_path, f)
    with pytest.raises(ArxivTimeoutError):
        client.search(run_id, "graph")
    assert sleeps == []


def test_stopped_run_never_fetches(tmp_path):
    f = FakeFetcher(ok())
    client, _, run_id, factory = make(tmp_path, f)
    with factory() as s:
        s.execute(update(ResearchRun).where(ResearchRun.id == run_id).values(stop_requested=True))
        s.commit()
    with pytest.raises(GateBlocked) as exc:
        client.search(run_id, "graph")
    assert exc.value.code == BlockCode.STOPPED
    assert f.urls == []


def test_stop_during_retry_propagates(tmp_path):
    client, _, run_id, factory = make(tmp_path, None)

    def fetch(url):
        with factory() as s:  # kill switch flips mid-run
            s.execute(update(ResearchRun).where(ResearchRun.id == run_id).values(stop_requested=True))
            s.commit()
        return FetchResult(429, "")

    client._fetch = fetch
    with pytest.raises(GateBlocked) as exc:
        client.search(run_id, "graph")
    assert exc.value.code == BlockCode.STOPPED


def test_blocked_url_never_fetched(tmp_path, monkeypatch):
    f = FakeFetcher(ok())
    client, _, run_id, _ = make(tmp_path, f)
    # Simulate a misconfigured base URL pointing at a non-allowlisted host.
    monkeypatch.setattr("app.sources.arxiv.API_URL", "https://evil.example.com/api/query")
    with pytest.raises(GateBlocked) as exc:
        client.search(run_id, "graph")
    assert exc.value.code == BlockCode.DOMAIN_NOT_ALLOWED
    assert f.urls == []
