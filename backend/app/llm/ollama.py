"""Ollama provider: the local model for small tasks.

Facts below were checked against a real Ollama 0.40.16 on 2026-11-22:
- POST {base_url}/api/chat with stream=false returns one JSON object whose
  reply is `message.content`, and usage in `prompt_eval_count` / `eval_count`.
- qwen3.5 is a "thinking" model. Without `think: false` it writes its reasoning
  to `message.thinking`, spends the whole token cap on it, and returns EMPTY
  `content` with done_reason "length". So we always send think=false, and we
  treat an empty reply as a failure instead of passing "" downstream.

This class only talks to one host. It never checks permission; that is the
gate's job via gated_complete() (CLAUDE.md rule 1).
"""

import httpx

from app.config import Settings
from app.llm.provider import (
    LLMRequest,
    LLMResponse,
    ProviderError,
    ProviderTimeout,
    build_prompt,
    estimate_tokens,
)


class OllamaProvider:
    name = "ollama"

    def __init__(
        self,
        base_url: str,
        model: str,
        *,
        transport: httpx.BaseTransport | None = None,  # tests inject a fake network
    ):
        self.model = model
        self.endpoint = base_url.rstrip("/") + "/api/chat"
        # Redirects off: a redirect could leave the host the gate approved.
        self._client = httpx.Client(transport=transport, follow_redirects=False)

    @classmethod
    def from_settings(cls, settings: Settings) -> "OllamaProvider":
        return cls(settings.local_llm_url, settings.local_llm_model)

    def complete(self, request: LLMRequest) -> LLMResponse:
        prompt = build_prompt(request)
        payload: dict = {
            "model": self.model,
            "messages": [{"role": "user", "content": prompt}],
            "stream": False,
            "think": False,  # see module docstring: thinking eats the token cap
            "options": {"num_predict": request.max_output_tokens},
        }
        if request.json_mode:
            payload["format"] = "json"
        data = self._post(payload, request.timeout_s)

        message = data.get("message")
        text = message.get("content") if isinstance(message, dict) else None
        if not isinstance(text, str) or not text.strip():
            # e.g. the model ran out of tokens before answering. Never return "".
            raise ProviderError(
                f"empty reply (done_reason={data.get('done_reason', 'unknown')})"
            )
        return LLMResponse(
            text=text,
            # Fall back to our estimate if Ollama omits a count, so budget
            # accounting never silently records zero.
            input_tokens=_count(data.get("prompt_eval_count"), estimate_tokens(prompt)),
            output_tokens=_count(data.get("eval_count"), estimate_tokens(text)),
            provider=self.name,
            model=self.model,
        )

    def _post(self, payload: dict, timeout_s: float) -> dict:
        # Error text carries the status code or exception type only, never the
        # response body: a body may hold model output or external content.
        try:
            response = self._client.post(self.endpoint, json=payload, timeout=timeout_s)
        except httpx.TimeoutException as exc:
            raise ProviderTimeout(f"ollama timed out after {timeout_s}s") from exc
        except httpx.HTTPError as exc:
            raise ProviderError(f"ollama request failed: {type(exc).__name__}") from exc
        if response.status_code != 200:
            raise ProviderError(f"ollama returned HTTP {response.status_code}")
        try:
            data = response.json()
        except ValueError as exc:
            raise ProviderError("ollama returned invalid JSON") from exc
        if not isinstance(data, dict):
            raise ProviderError("ollama returned an unexpected JSON shape")
        return data


def _count(value: object, fallback: int) -> int:
    """Use Ollama's token count when it is a sane non-negative int."""
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    return fallback
