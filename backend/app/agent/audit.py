"""Audit service: the ONLY code allowed to write `run_events` (CLAUDE.md).

Why it is built this way:
- Redaction lives here, not at call sites, so a caller that forgets to scrub
  still cannot leak a secret into the trail (rule 9).
- Each event is committed immediately in its own transaction, so a crash
  mid-run leaves the trail intact up to that moment.
- A failed write RAISES. The safety gate treats "cannot record" as "cannot
  proceed": an action with no audit record must not happen (rule 11).
"""

import re
from collections.abc import Iterable
from enum import Enum
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import RunEvent

MAX_TEXT_CHARS = 500
REDACTED = "[REDACTED]"

# Common secret shapes. The configured key itself is also scrubbed by value.
_SECRET_PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9_\-]{8,}"),
    re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-]{8,}"),
    re.compile(r"(?i)(api[_-]?key|token|secret|password)\s*[=:]\s*\S+"),
]


class EventType(str, Enum):
    RUN_STARTED = "RUN_STARTED"
    STATE_TRANSITION = "STATE_TRANSITION"
    TOOL_CALL = "TOOL_CALL"
    LLM_CALL = "LLM_CALL"
    DECISION = "DECISION"  # keep/discard a paper, with reason
    GATE_BLOCK = "GATE_BLOCK"  # the gate refused something
    STOP_REQUESTED = "STOP_REQUESTED"
    RUN_STOPPED = "RUN_STOPPED"
    RUN_COMPLETED = "RUN_COMPLETED"
    ERROR = "ERROR"


class AuditError(RuntimeError):
    """The event could not be written. Callers must not proceed."""


class AuditService:
    def __init__(self, session_factory: sessionmaker[Session], secrets: Iterable[str] = ()):
        self._session_factory = session_factory
        # Ignore empty strings: replacing "" would corrupt every message.
        self._secrets = [s for s in secrets if s]

    def _scrub(self, text: str) -> str:
        for secret in self._secrets:
            text = text.replace(secret, REDACTED)
        for pattern in _SECRET_PATTERNS:
            text = pattern.sub(REDACTED, text)
        return text

    def _clean_text(self, text: str | None, limit: int = MAX_TEXT_CHARS) -> str | None:
        if text is None:
            return None
        text = self._scrub(text)  # scrub first so a secret cut in half is not left behind
        if len(text) > limit:
            text = text[:limit] + "...[truncated]"
        return text

    def _clean_value(self, value: Any) -> Any:
        """Recursively scrub metadata so nested values cannot smuggle secrets."""
        if isinstance(value, str):
            return self._clean_text(value)
        if isinstance(value, dict):
            return {str(k): self._clean_value(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [self._clean_value(v) for v in value]
        if value is None or isinstance(value, (int, float, bool)):
            return value
        return self._clean_text(str(value))  # unknown types: store a safe string

    def record(
        self,
        run_id: int,
        event_type: EventType,
        *,
        step: str | None = None,
        tool_name: str | None = None,
        message: str | None = None,
        status: str | None = None,
        duration_ms: int | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> int:
        """Write one event and return its id."""
        event = RunEvent(
            run_id=run_id,
            event_type=event_type.value,
            # tool_name can be a model-supplied string (a refused tool request), so
            # it gets the same scrubbing as message, and the column's length cap.
            step=self._clean_text(step, limit=100),
            tool_name=self._clean_text(tool_name, limit=100),
            message=self._clean_text(message),
            status=status,
            duration_ms=duration_ms,
            metadata_json=self._clean_value(metadata or {}),
        )
        try:
            with self._session_factory() as session:
                session.add(event)
                session.commit()
                return event.id
        except SQLAlchemyError as exc:
            raise AuditError(f"could not write audit event {event_type.value}: {exc}") from exc

    def list_events(self, run_id: int) -> list[RunEvent]:
        """Read-only view, oldest first. Used by the API and tests."""
        with self._session_factory() as session:
            stmt = select(RunEvent).where(RunEvent.run_id == run_id).order_by(RunEvent.id)
            return list(session.scalars(stmt))
