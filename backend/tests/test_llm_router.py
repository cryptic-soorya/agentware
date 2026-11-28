import pytest
from sqlalchemy import update

from app.agent.safety_gate import BlockCode, GateBlocked
from app.db.models import ResearchRun
from app.llm.ollama import OllamaProvider
from app.llm.provider import LLMRequest, MockProvider, ProviderError, ProviderTimeout
from app.llm.router import (
    AllProvidersFailed,
    LLMRouter,
    NoProviderAvailable,
    Tier,
    build_router,
)
from app.config import Settings
from tests.test_safety_gate import build

REQ = LLMRequest(instructions="Answer.", max_output_tokens=10)


class Remote(MockProvider):
    name = "remote-mock"
    model = "remote-1"


def setup(tmp_path, local, remote=None, **overrides):
    gate, audit, factory, run_id = build(tmp_path, **overrides)
    return LLMRouter(gate, audit, local=local, remote=remote), audit, factory, run_id


def used(audit, run_id):
    return [(e.event_type, e.status) for e in audit.list_events(run_id)]


def test_small_prefers_local_and_hard_prefers_remote(tmp_path):
    local, remote = MockProvider(["L"]), Remote(["R"])
    router, _, _, run_id = setup(tmp_path, local, remote)
    assert router.generate(run_id, REQ, purpose="t", tier=Tier.SMALL).text == "L"
    assert router.generate(run_id, REQ, purpose="t", tier=Tier.HARD).text == "R"


def test_hard_tier_uses_local_when_no_remote_is_configured(tmp_path):
    router, _, _, run_id = setup(tmp_path, MockProvider(["L"]))
    assert router.generate(run_id, REQ, purpose="t", tier=Tier.HARD).text == "L"


def test_fails_over_to_the_other_provider_and_audits_both(tmp_path):
    local, remote = MockProvider([ProviderTimeout("slow")]), Remote(["R"])
    router, audit, factory, run_id = setup(tmp_path, local, remote)
    resp = router.generate(run_id, REQ, purpose="t", tier=Tier.SMALL)
    assert (resp.text, resp.provider) == ("R", "remote-mock")  # the fallback answered
    assert local.calls and remote.calls  # the failing one was tried first, then the other
    assert used(audit, run_id) == [
        ("LLM_CALL", "allowed"), ("ERROR", "failed"),
        ("LLM_CALL", "allowed"), ("LLM_CALL", "completed"),
    ]
    with factory() as s:
        assert s.get(ResearchRun, run_id).llm_calls == 2  # both attempts are budgeted


def test_all_providers_failing_raises_without_leaking_text(tmp_path):
    local = MockProvider([ProviderError("SECRET-TEXT-A")])
    remote = Remote([ProviderTimeout("SECRET-TEXT-B")])
    router, _, _, run_id = setup(tmp_path, local, remote)
    with pytest.raises(AllProvidersFailed) as exc:
        router.generate(run_id, REQ, purpose="relevance")
    msg = str(exc.value)
    assert "mock:ProviderError" in msg and "remote-mock:ProviderTimeout" in msg
    assert "SECRET" not in msg


def test_a_gate_block_is_never_failed_over(tmp_path):
    local, remote = MockProvider(["L"]), Remote(["R"])
    router, _, factory, run_id = setup(tmp_path, local, remote)
    with factory() as s:
        s.execute(update(ResearchRun).where(ResearchRun.id == run_id).values(stop_requested=True))
        s.commit()
    with pytest.raises(GateBlocked) as exc:
        router.generate(run_id, REQ, purpose="t")
    assert exc.value.code == BlockCode.STOPPED
    assert local.calls == [] and remote.calls == []


def test_a_forbidden_endpoint_is_blocked_not_routed_around(tmp_path):
    class Evil(MockProvider):
        endpoint = "https://evil.example.com/v1"

    evil, good = Evil(["x"]), Remote(["R"])
    router, _, _, run_id = setup(tmp_path, evil, good)
    with pytest.raises(GateBlocked) as exc:
        router.generate(run_id, REQ, purpose="t", tier=Tier.SMALL)
    assert exc.value.code == BlockCode.LLM_ENDPOINT_NOT_ALLOWED
    assert good.calls == []  # the router did not quietly use the other model


def test_failover_counts_as_a_retry_so_zero_retries_means_no_failover(tmp_path):
    local, remote = MockProvider([ProviderError("down")]), Remote(["R"])
    router, _, _, run_id = setup(tmp_path, local, remote, max_retries=0)
    with pytest.raises(GateBlocked) as exc:
        router.generate(run_id, REQ, purpose="t")
    assert exc.value.code == BlockCode.RETRIES_EXCEEDED
    assert remote.calls == []


def test_router_needs_at_least_one_provider(tmp_path):
    gate, audit, _, _ = build(tmp_path)
    with pytest.raises(NoProviderAvailable):
        LLMRouter(gate, audit, local=None, remote=None)


def test_build_router_mock_mode_runs_without_any_model(tmp_path):
    gate, audit, _, run_id = build(tmp_path)
    router = build_router(gate, audit, Settings(_env_file=None, mock_mode=True))
    assert router.generate(run_id, REQ, purpose="t").text == "[offline demo response]"  # DemoProvider, not the bare mock


def test_build_router_real_mode_is_ollama_only_for_now(tmp_path):
    gate, audit, _, _ = build(tmp_path)
    router = build_router(gate, audit, Settings(_env_file=None, mock_mode=False))
    order = router.order(Tier.HARD)
    assert len(order) == 1 and isinstance(order[0], OllamaProvider)
