import json
import os

import httpx
import pytest

from app.agent.safety_gate import BlockCode, GateBlocked
from app.config import Settings
from app.llm.ollama import OllamaProvider
from app.llm.provider import LLMRequest, ProviderError, ProviderTimeout, gated_complete
from tests.test_safety_gate import build

URL = "http://localhost:11434"

# Shape copied from a real Ollama 0.40.16 reply (2026-11-22).
GOOD = {
    "model": "qwen3.5:9b",
    "message": {"role": "assistant", "content": '{"ok": true}'},
    "done": True,
    "done_reason": "stop",
    "prompt_eval_count": 23,
    "eval_count": 6,
}


def provider_with(handler) -> OllamaProvider:
    return OllamaProvider(URL, "qwen3.5:9b", transport=httpx.MockTransport(handler))


def ok(_request):
    return httpx.Response(200, json=GOOD)


REQ = LLMRequest(instructions="Answer.", untrusted_text="abstract", json_mode=True,
                 max_output_tokens=50)


def test_success_parses_text_and_real_token_counts():
    resp = provider_with(ok).complete(REQ)
    assert resp.text == '{"ok": true}'
    assert (resp.input_tokens, resp.output_tokens) == (23, 6)
    assert (resp.provider, resp.model) == ("ollama", "qwen3.5:9b")


def test_request_payload_is_what_we_verified_against_real_ollama():
    seen = {}

    def handler(request: httpx.Request):
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=GOOD)

    provider_with(handler).complete(REQ)
    body = seen["body"]
    assert seen["url"] == "http://localhost:11434/api/chat"
    assert body["stream"] is False
    assert body["think"] is False  # without it qwen3.5 returns empty content
    assert body["format"] == "json"
    assert body["options"] == {"num_predict": 50}
    assert "<<<UNTRUSTED_DATA" in body["messages"][0]["content"]  # fenced


def test_no_json_format_unless_requested():
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=GOOD)

    provider_with(handler).complete(LLMRequest(instructions="hi"))
    assert "format" not in seen["body"]


def test_empty_content_is_a_failure_not_an_empty_answer():
    # What real qwen3.5 returned when thinking ate the cap.
    bad = {**GOOD, "message": {"role": "assistant", "content": "", "thinking": "..."},
           "done_reason": "length"}
    with pytest.raises(ProviderError, match="done_reason=length"):
        provider_with(lambda r: httpx.Response(200, json=bad)).complete(REQ)


def test_timeout_maps_to_provider_timeout():
    def handler(request):
        raise httpx.ReadTimeout("slow")

    with pytest.raises(ProviderTimeout):
        provider_with(handler).complete(REQ)


def test_connection_refused_maps_to_provider_error():
    def handler(request):
        raise httpx.ConnectError("refused")

    with pytest.raises(ProviderError, match="ConnectError"):
        provider_with(handler).complete(REQ)


def test_http_500_and_error_text_never_includes_the_body():
    secret_body = "model said: SECRET-ABSTRACT-TEXT"
    with pytest.raises(ProviderError) as exc:
        provider_with(lambda r: httpx.Response(500, text=secret_body)).complete(REQ)
    assert "500" in str(exc.value) and "SECRET" not in str(exc.value)


def test_redirect_is_not_followed():
    def handler(request):
        return httpx.Response(302, headers={"location": "https://evil.example.com/"})

    with pytest.raises(ProviderError, match="302"):
        provider_with(handler).complete(REQ)


@pytest.mark.parametrize("response", [
    httpx.Response(200, text="not json"),
    httpx.Response(200, json=["a", "list"]),
    httpx.Response(200, json={"message": "wrong shape"}),
    httpx.Response(200, json={"message": {"content": None}}),
])
def test_malformed_replies_raise_provider_error(response):
    with pytest.raises(ProviderError):
        provider_with(lambda r: response).complete(REQ)


def test_missing_or_bad_token_counts_fall_back_to_estimates():
    data = {**GOOD, "prompt_eval_count": None, "eval_count": -5}
    resp = provider_with(lambda r: httpx.Response(200, json=data)).complete(REQ)
    assert resp.input_tokens > 0 and resp.output_tokens > 0


def test_from_settings_uses_configured_url_and_model():
    p = OllamaProvider.from_settings(
        Settings(_env_file=None, local_llm_url="http://host.docker.internal:11434/",
                 local_llm_model="m")
    )
    assert p.endpoint == "http://host.docker.internal:11434/api/chat" and p.model == "m"


def test_default_endpoint_passes_the_gate_through_gated_complete(tmp_path):
    env = build(tmp_path)
    gate, audit, _, run_id = env
    resp = gated_complete(gate, audit, run_id, provider_with(ok), REQ, purpose="t")
    assert resp.text == '{"ok": true}'


def test_a_non_allowlisted_ollama_url_is_blocked_before_any_request(tmp_path):
    gate, audit, _, run_id = build(tmp_path)
    called = []

    def handler(request):
        called.append(1)
        return httpx.Response(200, json=GOOD)

    evil = OllamaProvider("https://evil.example.com", "m",
                          transport=httpx.MockTransport(handler))
    with pytest.raises(GateBlocked) as exc:
        gated_complete(gate, audit, run_id, evil, REQ, purpose="t")
    assert exc.value.code == BlockCode.LLM_ENDPOINT_NOT_ALLOWED
    assert called == []


@pytest.mark.skipif(not os.environ.get("RUN_LIVE_LLM"), reason="set RUN_LIVE_LLM=1 for a real call")
def test_live_ollama_smoke():
    """Real call to the local Ollama. Off by default so the suite needs no model."""
    model = os.environ.get("LIVE_LLM_MODEL", "llama3.2:3b")
    resp = OllamaProvider(URL, model).complete(
        LLMRequest(instructions='Reply with the JSON {"ok": true} only.',
                   json_mode=True, max_output_tokens=30, timeout_s=300)
    )
    assert resp.text.strip() and resp.output_tokens > 0
