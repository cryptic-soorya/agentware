"""Database tables (plan.md section 6, fields from idea.md section 16).

Design notes, the "why":
- Timestamps are stored as timezone-aware UTC, so runs compare correctly
  wherever a judge's machine is.
- Lists (keywords, authors, datasets...) are JSON columns: SQLite has no array
  type and we never query inside them.
- `papers.stage` records the last stage a paper completed. Re-running a
  pipeline skips work already done, which is our cheap idempotency.
- `research_runs.stop_requested` is the kill-switch flag. It lives in the DB,
  not in memory, so it survives a restart and any task can read it.
"""

from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy import JSON, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class Mission(Base):
    __tablename__ = "missions"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    research_question: Mapped[str] = mapped_column(Text)
    keywords: Mapped[list[str]] = mapped_column(JSON, default=list)
    sources: Mapped[list[str]] = mapped_column(JSON, default=lambda: ["arxiv"])
    scan_frequency: Mapped[str] = mapped_column(String(50), default="daily")
    relevance_threshold: Mapped[float] = mapped_column(Float, default=0.5)
    auto_analyze: Mapped[bool] = mapped_column(default=True)
    active: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Paper(Base):
    __tablename__ = "papers"
    # Dedup rule: the same paper from the same source is stored once.
    __table_args__ = (UniqueConstraint("source", "external_id", name="uq_paper_source_external"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    # The mission that first discovered this paper. Papers are stored once
    # (dedup), so this is "first found under", not "relevant only to".
    mission_id: Mapped[int | None] = mapped_column(ForeignKey("missions.id"))
    external_id: Mapped[str] = mapped_column(String(100))
    source: Mapped[str] = mapped_column(String(50))
    doi: Mapped[str | None] = mapped_column(String(200))
    title: Mapped[str] = mapped_column(Text)
    abstract: Mapped[str | None] = mapped_column(Text)  # may be missing (failure case)
    authors: Mapped[list[str]] = mapped_column(JSON, default=list)
    publication_date: Mapped[date | None]
    pdf_url: Mapped[str | None] = mapped_column(Text)
    local_path: Mapped[str | None] = mapped_column(Text)
    relevance_score: Mapped[float | None]
    novelty_score: Mapped[float | None]
    decision_reason: Mapped[str | None] = mapped_column(Text)  # why kept or discarded
    stage: Mapped[str] = mapped_column(String(30), default="DISCOVERED")
    status: Mapped[str] = mapped_column(String(30), default="ACTIVE")  # ACTIVE|DISCARDED|FAILED
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class PaperAnalysis(Base):
    __tablename__ = "paper_analysis"

    id: Mapped[int] = mapped_column(primary_key=True)
    paper_id: Mapped[int] = mapped_column(ForeignKey("papers.id"), unique=True)
    problem: Mapped[str | None] = mapped_column(Text)
    methodology: Mapped[str | None] = mapped_column(Text)
    key_findings: Mapped[list[str]] = mapped_column(JSON, default=list)
    limitations: Mapped[list[str]] = mapped_column(JSON, default=list)
    future_work: Mapped[list[str]] = mapped_column(JSON, default=list)
    datasets: Mapped[list[str]] = mapped_column(JSON, default=list)
    metrics: Mapped[list[str]] = mapped_column(JSON, default=list)
    abstract_only: Mapped[bool] = mapped_column(default=False)  # PDF unavailable: lower confidence
    model_version: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Claim(Base):
    __tablename__ = "claims"

    id: Mapped[int] = mapped_column(primary_key=True)
    paper_id: Mapped[int] = mapped_column(ForeignKey("papers.id"))
    mission_id: Mapped[int] = mapped_column(ForeignKey("missions.id"))
    claim_text: Mapped[str] = mapped_column(Text)
    normalized_claim: Mapped[str | None] = mapped_column(Text)
    claim_type: Mapped[str | None] = mapped_column(String(50))
    confidence: Mapped[float | None]
    dataset: Mapped[str | None] = mapped_column(Text)
    methodology: Mapped[str | None] = mapped_column(Text)
    metric: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Evidence(Base):
    __tablename__ = "evidence"

    id: Mapped[int] = mapped_column(primary_key=True)
    claim_id: Mapped[int] = mapped_column(ForeignKey("claims.id"))
    paper_id: Mapped[int] = mapped_column(ForeignKey("papers.id"))
    section: Mapped[str | None] = mapped_column(String(200))
    page_number: Mapped[int | None]
    excerpt: Mapped[str] = mapped_column(Text)
    # Rule 4: starts UNVERIFIED; only a string match against the PDF text flips it.
    verification_status: Mapped[str] = mapped_column(String(20), default="UNVERIFIED")


class ClaimRelation(Base):
    __tablename__ = "claim_relations"
    __table_args__ = (UniqueConstraint("claim_id_a", "claim_id_b", name="uq_claim_pair"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    claim_id_a: Mapped[int] = mapped_column(ForeignKey("claims.id"))
    claim_id_b: Mapped[int] = mapped_column(ForeignKey("claims.id"))
    relation_type: Mapped[str] = mapped_column(String(20))  # SUPPORTS|CONTRADICTS|EXTENDS|RELATED
    explanation: Mapped[str | None] = mapped_column(Text)
    confidence: Mapped[float | None]
    verification_status: Mapped[str] = mapped_column(String(20), default="POTENTIAL")


class ResearchRun(Base):
    __tablename__ = "research_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    mission_id: Mapped[int] = mapped_column(ForeignKey("missions.id"))
    trigger_type: Mapped[str] = mapped_column(String(20), default="MANUAL")
    status: Mapped[str] = mapped_column(String(20), default="IDLE")  # state machine, plan section 7
    stop_requested: Mapped[bool] = mapped_column(default=False)
    stopped_reason: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    papers_found: Mapped[int] = mapped_column(Integer, default=0)
    papers_processed: Mapped[int] = mapped_column(Integer, default=0)
    errors: Mapped[int] = mapped_column(Integer, default=0)
    llm_calls: Mapped[int] = mapped_column(Integer, default=0)
    tokens_used: Mapped[int] = mapped_column(Integer, default=0)
    cost_estimate: Mapped[float] = mapped_column(Float, default=0.0)


class RunEvent(Base):
    """The audit trail. Only the audit service (a later task) may write here."""

    __tablename__ = "run_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("research_runs.id"), index=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    event_type: Mapped[str] = mapped_column(String(50))
    step: Mapped[str | None] = mapped_column(String(50))
    tool_name: Mapped[str | None] = mapped_column(String(100))
    message: Mapped[str | None] = mapped_column(Text)  # input/output summaries, never secrets
    status: Mapped[str | None] = mapped_column(String(20))
    duration_ms: Mapped[int | None]
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class Brief(Base):
    __tablename__ = "briefs"

    id: Mapped[int] = mapped_column(primary_key=True)
    mission_id: Mapped[int] = mapped_column(ForeignKey("missions.id"))
    run_id: Mapped[int] = mapped_column(ForeignKey("research_runs.id"), unique=True)  # one per run
    content: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Task(Base):
    """Deadline tracking (P3, minimal). Table exists per plan section 6."""

    __tablename__ = "tasks"

    id: Mapped[int] = mapped_column(primary_key=True)
    mission_id: Mapped[int | None] = mapped_column(ForeignKey("missions.id"))
    paper_id: Mapped[int | None] = mapped_column(ForeignKey("papers.id"))
    title: Mapped[str] = mapped_column(Text)
    due_date: Mapped[date | None]
    status: Mapped[str] = mapped_column(String(20), default="OPEN")
    priority: Mapped[str] = mapped_column(String(10), default="MEDIUM")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
