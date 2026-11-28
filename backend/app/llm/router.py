"""Two-tier LLM router with failover (decided with Soorya, 2026-11-22).

Callers say how hard the task is (Tier), never which model to use:
  SMALL -> local model first, remote as fallback
  HARD  -> remote model first, local as fallback
Today only the local model is configured (the Gemini project has no generation
access yet), so both tiers run on Ollama. Adding Gemini later means changing
`build_router`, not any caller.

Rules this file keeps:
- Every attempt goes through gated_complete(), so each one is authorized,
  budgeted and audited (rule 1). The router never calls a provider itself.
- A provider FAULT (timeout, empty reply, HTTP error) triggers failover. A gate
  BLOCK never does: a block is a decision (stop flag, budget, forbidden host),
  and retrying it on another model would turn the kill switch into a suggestion.
- A failover is a retry, so it must pass gate.authorize_retry (rule 6). With
  max_retries=0 there is therefore no failover; that is intended.
"""

from enum import Enum

from app.agent.audit import AuditService
from app.agent.safety_gate import SafetyGate
from app.config import Settings
from app.llm.demo import DemoProvider
from app.llm.ollama import OllamaProvider
from app.llm.provider import (
    LLMProvider,
    LLMRequest,
    LLMResponse,
    MockProvider,
    ProviderError,
    gated_complete,
)


class Tier(str, Enum):
    SMALL = "small"  # filtering, scoring, short extractions
    HARD = "hard"  # claim extraction and comparison, long reasoning


class NoProviderAvailable(Exception):
    """The router was built with no providers at all (a setup error)."""


class AllProvidersFailed(ProviderError):
    """Every provider in the order failed. The message lists provider names and
    error types only, never response text."""


class LLMRouter:
    def __init__(
        self,
        gate: SafetyGate,
        audit: AuditService,
        *,
        local: LLMProvider | None,
        remote: LLMProvider | None = None,
    ):
        if local is None and remote is None:
            raise NoProviderAvailable("configure at least one LLM provider")
        self._gate = gate
        self._audit = audit
        self._local = local
        self._remote = remote

    def order(self, tier: Tier) -> list[LLMProvider]:
        """Providers to try, best first, skipping any that are not configured."""
        pair = [self._local, self._remote] if tier is Tier.SMALL else [self._remote, self._local]
        return [p for p in pair if p is not None]

    def generate(
        self, run_id: int, request: LLMRequest, *, purpose: str, tier: Tier = Tier.SMALL
    ) -> LLMResponse:
        failures: list[str] = []
        for attempt, provider in enumerate(self.order(tier)):
            if attempt > 0:
                # GateBlocked here (retries exhausted, stop flag) propagates on purpose.
                self._gate.authorize_retry(run_id, "llm", attempt)
            try:
                return gated_complete(
                    self._gate, self._audit, run_id, provider, request, purpose=purpose
                )
            except ProviderError as exc:
                # gated_complete already audited this failure (rule 11).
                failures.append(f"{provider.name}:{type(exc).__name__}")
        raise AllProvidersFailed(f"{purpose}: all providers failed ({', '.join(failures)})")


def build_router(gate: SafetyGate, audit: AuditService, settings: Settings) -> LLMRouter:
    """Mock mode runs with no model and no key; otherwise local Ollama only.

    The remote (Gemini) slot is deliberately empty until generation is verified
    on a working project; see progress.md."""
    if settings.mock_mode:
        # DemoProvider, not MockProvider: valid replies for every task, so an
        # offline run completes instead of failing validation everywhere.
        return LLMRouter(gate, audit, local=DemoProvider())
    return LLMRouter(gate, audit, local=OllamaProvider.from_settings(settings))
