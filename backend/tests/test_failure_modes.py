"""CLAUDE.md failure list, end to end through the composed orchestrator.

The unit files already cover each tool in isolation (client retries, downloader,
extractor, router). These tests close the gap above them: with a real
orchestrator, gate and audit trail, does a failure end the run the right way,
stay visible (rule 11), and leave later stages doing the right thing (rule 3:
never crash a whole run for one paper)?
"""

import asyncio
import threading

import httpx
import pytest

from adversarial_env import (
    ARXIV, HOSTILE, Env, Network, analysis_reply, read_fixture, relevance_reply,
)
from app.llm.provider import (
    LLMRequest, LLMResponse, MockProvider, ProviderError, ProviderTimeout,
)
from app.sources.arxiv import FetchResult, FetchTimeout


def fixture(name: str) -> str:
    return read_fixture(ARXIV / name)


def ended_ok_or_partial(env, run_id):
    assert env.run_row(run_id).status in {"COMPLETE", "PARTIAL"}


# ---------- source failures ----------

def test_source_timeout_ends_the_run_partial_visibly_and_does_no_later_work(tmp_path, monkeypatch):
    env = Env(tmp_path, monkeypatch, feed=[FetchTimeout("slow")])
    run_id = env.run_to_end()
    row = env.run_row(run_id)
    assert row.status == "PARTIAL" and row.errors == 1
    assert env.events(run_id, "ERROR"), "a failed source must be in the audit trail"
    assert env.papers() == [] and env.provider.calls == [] and env.network.requests == []


@pytest.mark.parametrize("status", [429, 500, 503])
def test_source_that_keeps_failing_is_retried_a_bounded_number_of_times_and_audited(
        tmp_path, monkeypatch, status):
    env = Env(tmp_path, monkeypatch, feed=[FetchResult(status, "")])
    run_id = env.run_to_end()
    assert len(env.feed_calls) == 1 + env.settings.max_retries  # bounded (rule 6)
    codes = [b.metadata_json.get("code") for b in env.events(run_id, "GATE_BLOCK")]
    assert "RETRIES_EXCEEDED" in codes  # the stop is visible (rule 11)
    assert env.run_row(run_id).status in {"PARTIAL", "FAILED"}
    assert env.papers() == [] and env.provider.calls == [] and env.network.requests == []


@pytest.mark.xfail(strict=True, reason=(
    "POSSIBLE BUG: when arXiv keeps returning 429/5xx, retries run out and the gate raises "
    "RETRIES_EXCEEDED. Orchestrator._handle_block treats that as non-budget, so the run ends "
    "FAILED with errors == 0 (a source timeout ends PARTIAL with errors == 1, and plan s9 "
    "says 'mark source failed, continue'). Suspected cause: RETRIES_EXCEEDED is not in "
    "_BUDGET_CODES and the discovery stage does not catch GateBlocked(RETRIES_EXCEEDED)."))
@pytest.mark.parametrize("status", [429, 500])
def test_exhausted_source_retries_end_partial_with_an_error_counted_like_a_timeout(
        tmp_path, monkeypatch, status):
    env = Env(tmp_path, monkeypatch, feed=[FetchResult(status, "")])
    run_id = env.run_to_end()
    row = env.run_row(run_id)
    assert row.status == "PARTIAL" and row.errors >= 1


def test_429_then_success_recovers_and_the_run_completes(tmp_path, monkeypatch):
    env = Env(tmp_path, monkeypatch, feed=[FetchResult(429, ""), fixture("normal.xml")])
    run_id = env.run_to_end()
    assert env.run_row(run_id).status == "COMPLETE"
    assert len(env.papers()) == 3 and len(env.feed_calls) == 2


def test_zero_retries_means_one_attempt_only(tmp_path, monkeypatch):
    env = Env(tmp_path, monkeypatch, feed=[FetchResult(500, "")], max_retries=0)
    env.run_to_end()
    assert len(env.feed_calls) == 1


# ---------- odd but valid feeds ----------

def test_empty_results_complete_cleanly_with_no_model_or_network_work(tmp_path, monkeypatch):
    env = Env(tmp_path, monkeypatch, feed=fixture("empty.xml"))
    run_id = env.run_to_end()
    assert env.run_row(run_id).status == "COMPLETE"
    assert env.papers() == [] and env.provider.calls == [] and env.network.requests == []


def test_duplicates_inside_one_feed_are_stored_once(tmp_path, monkeypatch):
    env = Env(tmp_path, monkeypatch, feed=fixture("duplicate.xml"))
    run_id = env.run_to_end()
    ended_ok_or_partial(env, run_id)
    ids = [p.external_id for p in env.papers()]
    assert len(ids) == len(set(ids)) == 2


def test_a_second_run_over_the_same_feed_adds_nothing(tmp_path, monkeypatch):
    env = Env(tmp_path, monkeypatch, feed=fixture("normal.xml"))
    env.run_to_end()
    before = [(p.id, p.external_id) for p in env.papers()]
    env.provider._script = [relevance_reply()] * 10 + [analysis_reply()] * 10
    env.run_to_end()
    assert [(p.id, p.external_id) for p in env.papers()] == before


def test_a_paper_with_no_abstract_does_not_crash_the_run(tmp_path, monkeypatch):
    env = Env(tmp_path, monkeypatch, feed=fixture("no_abstract.xml"))
    run_id = env.run_to_end()
    ended_ok_or_partial(env, run_id)
    assert len(env.papers()) == 1
    # Whatever the stages decided, nothing may be silently dropped: the paper
    # either advanced or has a recorded reason in the trail.
    assert env.events(run_id, "DECISION") or env.events(run_id, "ERROR")


@pytest.mark.parametrize("name", ["malformed_xml.xml", "doctype.xml"])
def test_unusable_feed_bodies_are_visible_failures_not_crashes(tmp_path, monkeypatch, name):
    env = Env(tmp_path, monkeypatch, feed=fixture(name))
    run_id = env.run_to_end()
    assert env.run_row(run_id).status in {"PARTIAL", "FAILED", "COMPLETE"}
    if env.papers() == []:
        assert env.events(run_id, "ERROR") or env.run_row(run_id).status == "COMPLETE"


# ---------- PDF failures, end to end ----------

def _first_paper_falls_back_to_abstract(env, run_id):
    ended_ok_or_partial(env, run_id)
    papers = env.papers()
    assert papers and {p.stage for p in papers} == {"CLAIMS_DONE"}
    assert all(a.abstract_only for a in env.analyses())


def test_a_broken_pdf_falls_back_to_the_abstract_and_the_run_finishes(tmp_path, monkeypatch):
    broken = (HOSTILE / "broken.pdf").read_bytes()
    net = Network(pdf_for=lambda url: httpx.Response(200, content=broken))
    env = Env(tmp_path, monkeypatch, network=net)
    run_id = env.run_to_end()
    _first_paper_falls_back_to_abstract(env, run_id)
    assert len(net.requests) == 3 and net.violations == []


def test_an_oversized_pdf_is_refused_audited_and_skipped(tmp_path, monkeypatch):
    big = (HOSTILE / "oversized.pdf").read_bytes()
    net = Network(pdf_for=lambda url: httpx.Response(200, content=big))
    env = Env(tmp_path, monkeypatch, network=net, max_pdf_bytes=10_000)
    run_id = env.run_to_end()
    _first_paper_falls_back_to_abstract(env, run_id)
    codes = [b.metadata_json.get("code") for b in env.events(run_id, "GATE_BLOCK")]
    assert codes.count("PDF_TOO_LARGE") == 3  # one audited refusal per paper
    assert not list((tmp_path / "pdfs").glob("*.pdf")), "an oversized PDF must not be cached"


def test_a_pdf_html_error_page_falls_back(tmp_path, monkeypatch):
    net = Network(pdf_for=lambda url: httpx.Response(200, content=b"<html>captcha</html>"))
    env = Env(tmp_path, monkeypatch, network=net)
    run_id = env.run_to_end()
    _first_paper_falls_back_to_abstract(env, run_id)


def test_pdf_server_errors_fall_back_after_bounded_retries(tmp_path, monkeypatch):
    import app.agent.compose as compose
    from app.tools.pdf_download import PdfDownloader

    # No real backoff sleeps: compose builds the downloader itself, so wrap it.
    monkeypatch.setattr(compose, "PdfDownloader",
                        lambda gate, **kw: PdfDownloader(gate, sleep=lambda s: None, **kw))
    net = Network(pdf_for=lambda url: httpx.Response(500))
    env = Env(tmp_path, monkeypatch, network=net)
    run_id = env.run_to_end()
    ended_ok_or_partial(env, run_id)
    per_url: dict[str, int] = {}
    for u in net.requests:
        per_url[u] = per_url.get(u, 0) + 1
    assert per_url and max(per_url.values()) <= 1 + env.settings.max_retries


# ---------- model failures, end to end ----------

@pytest.mark.parametrize("garbage", ["not json at all", "{", "[]", '{"score": "high"}', ""])
def test_malformed_model_output_never_crashes_the_run(tmp_path, monkeypatch, garbage):
    env = Env(tmp_path, monkeypatch, provider=MockProvider([garbage] * 30))
    run_id = env.run_to_end()
    row = env.run_row(run_id)
    assert row.status in {"PARTIAL", "COMPLETE"}  # never FAILED, never an exception
    assert env.analyses() == []  # nothing invented from garbage
    assert env.events(run_id, "ERROR") or env.events(run_id, "DECISION")


def test_model_output_with_only_a_repair_needed_recovers(tmp_path, monkeypatch):
    # First reply for each paper is garbage, the repair attempt is valid.
    script: list[str] = []
    for _ in range(3):
        script += ["garbage", relevance_reply()]
    for _ in range(3):
        script += ["garbage", analysis_reply()]
    env = Env(tmp_path, monkeypatch, provider=MockProvider(script))
    env.run_to_end()
    assert len(env.analyses()) == 3


@pytest.mark.parametrize("exc", [ProviderTimeout("slow"), ProviderError("500 from model")])
def test_a_model_that_always_fails_ends_the_run_partial_and_visibly(tmp_path, monkeypatch, exc):
    env = Env(tmp_path, monkeypatch, provider=MockProvider([exc] * 30))
    run_id = env.run_to_end()
    row = env.run_row(run_id)
    assert row.status == "PARTIAL" and row.errors >= 1
    assert any(e.status == "failed" for e in env.events(run_id, "ERROR"))
    assert env.analyses() == []
    assert {p.stage for p in env.papers()} == {"DISCOVERED"}  # left for the next run, not lost


def test_one_llm_timeout_does_not_stop_the_other_papers(tmp_path, monkeypatch):
    script = [ProviderTimeout("slow"), relevance_reply(), relevance_reply()]
    script += [analysis_reply()] * 5
    env = Env(tmp_path, monkeypatch, provider=MockProvider(script))
    run_id = env.run_to_end()
    stages = sorted(p.stage for p in env.papers())
    assert stages.count("CLAIMS_DONE") == 2 and stages.count("DISCOVERED") == 1
    assert env.run_row(run_id).status == "PARTIAL"


def test_the_llm_call_budget_ends_the_run_partial_not_failed(tmp_path, monkeypatch):
    env = Env(tmp_path, monkeypatch, max_llm_calls_per_run=2)
    run_id = env.run_to_end()
    assert env.run_row(run_id).status == "PARTIAL"
    assert len(env.provider.calls) == 2
    assert any(b.metadata_json.get("code") == "BUDGET_LLM_CALLS"
               for b in env.events(run_id, "GATE_BLOCK"))


# ---------- kill switch mid-run, past EVALUATE ----------

class GatedProvider:
    """Answers the first `free` calls normally, then hangs until released."""

    name, model, endpoint = "mock", "mock-1", "http://localhost/mock"

    def __init__(self, free: int):
        self.free = free
        self.calls = 0
        self.entered = threading.Event()
        self.release = threading.Event()

    def complete(self, request: LLMRequest) -> LLMResponse:
        self.calls += 1
        if self.calls <= self.free:
            text = relevance_reply() if self.calls <= 3 else analysis_reply()
            return LLMResponse(text=text, input_tokens=1, output_tokens=1,
                               provider=self.name, model=self.model)
        self.entered.set()
        self.release.wait(timeout=10)  # bounded so a broken test cannot hang the suite
        return LLMResponse(text=analysis_reply(), input_tokens=1, output_tokens=1,
                           provider=self.name, model=self.model)


def test_kill_switch_during_analyze_stops_the_run_and_blocks_further_calls(tmp_path, monkeypatch):
    provider = GatedProvider(free=4)  # 3 relevance calls + the first analysis, then hang
    env = Env(tmp_path, monkeypatch, provider=provider)
    orch = env.build()

    async def scenario():
        run_id = orch.launch(env.mission_id)
        for _ in range(500):
            if provider.entered.is_set():
                break
            await asyncio.sleep(0.01)
        assert provider.entered.is_set(), "run never reached the second ANALYZE call"
        result = await orch.kill_switch.stop(run_id, "test stop")
        provider.release.set()
        await asyncio.gather(*orch.kill_switch._tasks.get(run_id, []), return_exceptions=True)
        return run_id, result

    run_id, result = asyncio.run(scenario())
    row = env.run_row(run_id)
    assert row.status == "STOPPED" and row.stop_requested is True and result.cancelled_tasks >= 1
    types = [e.event_type for e in env.events(run_id)]
    assert "STOP_REQUESTED" in types and "RUN_STOPPED" in types
    assert provider.calls == 5  # the in-flight call finished; no NEW model call began after the stop
    assert "COMPLETE" not in {e.step for e in env.events(run_id, "STATE_TRANSITION")}


def test_kill_switch_during_a_pdf_download_stops_the_run_before_any_more_requests(tmp_path, monkeypatch):
    entered, release = threading.Event(), threading.Event()

    def slow_pdf(url):
        entered.set()
        release.wait(timeout=10)
        return httpx.Response(200, content=b"%PDF-1.4 late")

    net = Network(pdf_for=slow_pdf)
    env = Env(tmp_path, monkeypatch, network=net)
    orch = env.build()

    async def scenario():
        run_id = orch.launch(env.mission_id)
        for _ in range(500):
            if entered.is_set():
                break
            await asyncio.sleep(0.01)
        assert entered.is_set(), "run never reached RETRIEVE"
        await orch.kill_switch.stop(run_id, "test stop")
        release.set()
        await asyncio.gather(*orch.kill_switch._tasks.get(run_id, []), return_exceptions=True)
        return run_id

    run_id = asyncio.run(scenario())
    assert env.run_row(run_id).status == "STOPPED"
    assert len(net.requests) == 1  # only the in-flight request; no later paper was fetched
    assert env.analyses() == []
    assert "RUN_STOPPED" in [e.event_type for e in env.events(run_id)]
