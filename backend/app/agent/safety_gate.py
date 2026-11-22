"""The one safety gate (CLAUDE.md rule 1).

Every tool call and every LLM call must be authorized here first. The gate:
  1. checks the run is still active and the stop flag is clear,
  2. checks the run duration,
  3. checks the tool allowlist and the domain allowlist,
  4. checks and RESERVES budgets,
  5. writes an audit event for the decision, allowed or blocked.

Design rules, the "why":
- Fail closed: unknown run, terminal run, or an audit write failure all mean
  "blocked". An action we cannot record must not happen.
- The tool allowlist is a constant in code, not configuration, so nothing in
  the environment (or in an injected prompt) can widen it.
- Budgets are reserved with a single atomic UPDATE ... WHERE count < cap, so
  two concurrent tasks cannot both slip under the cap.
- The gate decides from backend state only. It never trusts what a model or a
  paper says about what is allowed (rule 2).
"""

import logging
from datetime import datetime, timezone
from enum import Enum
from urllib.parse import urlparse

from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from app.agent.audit import AuditError, AuditService, EventType
from app.agent.state import TERMINAL_STATUSES  # single source of truth for "run is over"
from app.config import Settings
from app.db.models import ResearchRun

logger = logging.getLogger(__name__)

# The complete set of tools the agent may ever use. Adding one is a code change
# and a code review, on purpose.
ALLOWED_TOOLS: frozenset[str] = frozenset({"arxiv_search", "pdf_download", "pdf_extract"})

# Hosts that are this machine (or its Docker host), where Ollama listens over
# plain http. Also a constant in code, for the same reason as the tool list.
LOCAL_LLM_HOSTS: frozenset[str] = frozenset({"localhost", "127.0.0.1", "host.docker.internal"})


class BlockCode(str, Enum):
    RUN_NOT_FOUND = "RUN_NOT_FOUND"
    RUN_NOT_ACTIVE = "RUN_NOT_ACTIVE"
    STOPPED = "STOPPED"
    DURATION_EXCEEDED = "DURATION_EXCEEDED"
    TOOL_NOT_ALLOWED = "TOOL_NOT_ALLOWED"
    DOMAIN_NOT_ALLOWED = "DOMAIN_NOT_ALLOWED"
    LLM_ENDPOINT_NOT_ALLOWED = "LLM_ENDPOINT_NOT_ALLOWED"
    BUDGET_LLM_CALLS = "BUDGET_LLM_CALLS"
    BUDGET_TOKENS = "BUDGET_TOKENS"
    BUDGET_PAPERS = "BUDGET_PAPERS"
    PDF_TOO_LARGE = "PDF_TOO_LARGE"
    RETRIES_EXCEEDED = "RETRIES_EXCEEDED"
    AUDIT_UNAVAILABLE = "AUDIT_UNAVAILABLE"


class GateBlocked(Exception):
    """The gate refused an action. Callers must skip it, never work around it."""

    def __init__(self, code: BlockCode, reason: str):
        super().__init__(f"{code.value}: {reason}")
        self.code = code
        self.reason = reason


class SafetyGate:
    def __init__(
        self,
        settings: Settings,
        session_factory: sessionmaker[Session],
        audit: AuditService,
    ):
        self._settings = settings
        self._session_factory = session_factory
        self._audit = audit

    # ---------- public API ----------

    def authorize_tool(
        self, run_id: int, tool_name: str, url: str | None = None, summary: str | None = None
    ) -> None:
        self._check_active(run_id, tool_name)
        self._check_tool_and_domain(run_id, tool_name, url)
        self._allow(run_id, EventType.TOOL_CALL, tool_name, summary)

    def authorize_llm(
        self, run_id: int, estimated_tokens: int, *, endpoint: str, summary: str | None = None
    ) -> None:
        """Reserve one LLM call and `estimated_tokens` tokens, or block.

        `endpoint` is required (not optional) so a caller cannot skip the host
        check by forgetting it."""
        self._check_active(run_id, "llm")
        if not self._llm_endpoint_allowed(endpoint):
            self._block(run_id, "llm", BlockCode.LLM_ENDPOINT_NOT_ALLOWED,
                        f"LLM host not allowed: {self._safe_host(endpoint)}")
        s = self._settings
        with self._session_factory() as session:
            result = session.execute(
                update(ResearchRun)
                .where(
                    ResearchRun.id == run_id,
                    ResearchRun.llm_calls < s.max_llm_calls_per_run,
                    ResearchRun.tokens_used + estimated_tokens <= s.max_tokens_per_run,
                )
                .values(
                    llm_calls=ResearchRun.llm_calls + 1,
                    tokens_used=ResearchRun.tokens_used + estimated_tokens,
                )
            )
            session.commit()
            reserved = result.rowcount == 1
            run = session.get(ResearchRun, run_id)
        if not reserved:
            if run is not None and run.llm_calls >= s.max_llm_calls_per_run:
                self._block(run_id, "llm", BlockCode.BUDGET_LLM_CALLS,
                            f"LLM call cap {s.max_llm_calls_per_run} reached")
            self._block(run_id, "llm", BlockCode.BUDGET_TOKENS,
                        f"token cap {s.max_tokens_per_run} would be exceeded")
        self._allow(run_id, EventType.LLM_CALL, "llm", summary)

    def settle_llm(self, run_id: int, estimated_tokens: int, actual_tokens: int) -> None:
        """Replace the reserved estimate with the real usage after the call."""
        with self._session_factory() as session:
            session.execute(
                update(ResearchRun)
                .where(ResearchRun.id == run_id)
                .values(tokens_used=ResearchRun.tokens_used - estimated_tokens + actual_tokens)
            )
            session.commit()

    def authorize_paper(self, run_id: int) -> None:
        """Reserve one paper slot (papers_processed counts papers started)."""
        self._check_active(run_id, "paper")
        cap = self._settings.max_papers_per_run
        with self._session_factory() as session:
            result = session.execute(
                update(ResearchRun)
                .where(ResearchRun.id == run_id, ResearchRun.papers_processed < cap)
                .values(papers_processed=ResearchRun.papers_processed + 1)
            )
            session.commit()
        if result.rowcount != 1:
            self._block(run_id, "paper", BlockCode.BUDGET_PAPERS, f"paper cap {cap} reached")

    def check_pdf_size(self, run_id: int, size_bytes: int) -> None:
        cap = self._settings.max_pdf_bytes
        if size_bytes > cap:
            self._block(run_id, "pdf_download", BlockCode.PDF_TOO_LARGE,
                        f"PDF is {size_bytes} bytes, cap is {cap}")

    def authorize_retry(self, run_id: int, tool_name: str, attempt: int) -> None:
        """`attempt` is the 1-based retry number (first retry = 1)."""
        self._check_active(run_id, tool_name)
        cap = self._settings.max_retries
        if attempt > cap:
            self._block(run_id, tool_name, BlockCode.RETRIES_EXCEEDED,
                        f"retry {attempt} exceeds cap {cap}")

    def check_run_active(self, run_id: int) -> None:
        """Stop flag, run state and duration only. The orchestrator calls this
        between stages so a stop is noticed even if a stage makes no gated call."""
        self._check_active(run_id, "orchestrator")

    # ---------- checks ----------

    def _check_active(self, run_id: int, target: str) -> None:
        with self._session_factory() as session:
            run = session.scalar(select(ResearchRun).where(ResearchRun.id == run_id))
            if run is None:
                self._block(run_id, target, BlockCode.RUN_NOT_FOUND, "no such run")
            if run.stop_requested:
                self._block(run_id, target, BlockCode.STOPPED, "stop flag is set")
            if run.status in TERMINAL_STATUSES:
                self._block(run_id, target, BlockCode.RUN_NOT_ACTIVE, f"run is {run.status}")
            started = run.started_at
        if started.tzinfo is None:  # SQLite drops tzinfo; we always store UTC
            started = started.replace(tzinfo=timezone.utc)
        elapsed = (datetime.now(timezone.utc) - started).total_seconds()
        if elapsed > self._settings.max_run_seconds:
            self._block(run_id, target, BlockCode.DURATION_EXCEEDED,
                        f"run exceeded {self._settings.max_run_seconds}s")

    def _check_tool_and_domain(self, run_id: int, tool_name: str, url: str | None) -> None:
        if tool_name not in ALLOWED_TOOLS:
            self._block(run_id, tool_name, BlockCode.TOOL_NOT_ALLOWED,
                        f"tool {tool_name!r} is not on the allowlist")
        if url is not None and not self._domain_allowed(url):
            self._block(run_id, tool_name, BlockCode.DOMAIN_NOT_ALLOWED,
                        f"URL host not allowed: {self._safe_host(url)}")

    def _domain_allowed(self, url: str) -> bool:
        """Exact hostname match over https. Parsing (not substring search) defeats
        tricks like arxiv.org.evil.com, evil.com/arxiv.org and arxiv.org@evil.com."""
        try:
            parsed = urlparse(url)
            host = parsed.hostname
            port = parsed.port  # raises ValueError on a malformed port
        except ValueError:
            return False
        if parsed.scheme != "https" or host is None or port not in (None, 443):
            return False
        return host.lower() in self._settings.allowed_domains

    def _llm_endpoint_allowed(self, url: str) -> bool:
        """Exact host match on the LLM allowlist. Remote hosts need https on 443;
        plain http is accepted only for the fixed local hosts, because Ollama
        speaks http on its own port. LOCAL_LLM_HOSTS is a code constant, so no
        environment setting can make a remote host reachable over plain http."""
        try:
            parsed = urlparse(url)
            host = parsed.hostname
            port = parsed.port
        except ValueError:
            return False
        if host is None or host.lower() not in self._settings.llm_allowed_hosts:
            return False
        if host.lower() in LOCAL_LLM_HOSTS:
            return parsed.scheme in ("http", "https")
        return parsed.scheme == "https" and port in (None, 443)

    @staticmethod
    def _safe_host(url: str) -> str:
        try:
            return urlparse(url).hostname or "<none>"
        except ValueError:
            return "<unparseable>"

    # ---------- helpers ----------

    def _allow(self, run_id: int, event: EventType, tool: str, summary: str | None) -> None:
        try:
            self._audit.record(run_id, event, tool_name=tool, message=summary, status="allowed")
        except AuditError as exc:
            raise GateBlocked(BlockCode.AUDIT_UNAVAILABLE, "cannot record audit event") from exc

    def _block(self, run_id: int, target: str, code: BlockCode, reason: str) -> None:
        """Audit the refusal, then raise. Always raises."""
        try:
            self._audit.record(
                run_id,
                EventType.GATE_BLOCK,
                tool_name=target,
                message=reason,
                status="blocked",
                metadata={"code": code.value},
            )
        except AuditError:
            # The raise below is what protects the system, so a broken audit
            # store must not turn a refusal into a crash. But it must not be
            # silent either (rule 11): surface it in the process log.
            logger.error("audit write failed while recording block %s", code.value)
        raise GateBlocked(code, reason)
