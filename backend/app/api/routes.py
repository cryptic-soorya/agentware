"""HTTP API: thin routes over the orchestrator, kill switch and audit service.

Why thin: the frontend only displays what this returns (CLAUDE.md), and the
safety rules live in the gate, not here. These routes never call a tool or an
LLM themselves, so the API cannot be a way around `safety_gate`.

Shared services live on `app.state.services` (built once at startup). That
matters for the kill switch: it keeps the registry of running asyncio tasks, so
the orchestrator and the stop endpoint MUST use the same instance.

Rule 6 (bounded): at most one active run per mission, so repeated clicks or a
script cannot pile up unbounded concurrent runs.
"""

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, aliased, sessionmaker

from app.agent.audit import AuditService
from app.agent.kill_switch import KillSwitch, RunNotFound
from app.agent.orchestrator import Orchestrator
from app.agent.state import TERMINAL_STATUSES
from app.config import Settings
from app.db.models import (
    Brief,
    Claim,
    ClaimRelation,
    Evidence,
    Mission,
    Paper,
    PaperAnalysis,
    ResearchRun,
)

router = APIRouter(prefix="/api")


@dataclass
class Services:
    settings: Settings
    session_factory: sessionmaker[Session]
    audit: AuditService
    kill_switch: KillSwitch
    orchestrator: Orchestrator


def services(request: Request) -> Services:
    return request.app.state.services


# ---------- request / response models ----------


class MissionIn(BaseModel):
    # Length limits: this text later reaches prompts and the DB, so keep it bounded.
    name: str = Field(min_length=1, max_length=200)
    research_question: str = Field(min_length=1, max_length=2000)
    keywords: list[str] = Field(default_factory=list, max_length=20)
    relevance_threshold: float = Field(default=0.5, ge=0.0, le=1.0)


class MissionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    research_question: str
    keywords: list[str]
    relevance_threshold: float
    active: bool
    created_at: datetime


class RunStartIn(BaseModel):
    mission_id: int


class RunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    mission_id: int
    trigger_type: str
    status: str
    stop_requested: bool
    stopped_reason: str | None
    started_at: datetime
    finished_at: datetime | None
    papers_found: int
    papers_processed: int
    errors: int
    llm_calls: int
    tokens_used: int


class EventOut(BaseModel):
    id: int
    timestamp: datetime
    event_type: str
    step: str | None
    tool_name: str | None
    message: str | None
    status: str | None
    duration_ms: int | None
    metadata: dict[str, Any]


class PaperOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    mission_id: int | None
    external_id: str
    source: str
    title: str
    abstract: str | None
    authors: list[str]
    publication_date: date | None
    pdf_url: str | None
    relevance_score: float | None
    decision_reason: str | None
    stage: str
    status: str
    created_at: datetime


class AnalysisOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    problem: str | None
    methodology: str | None
    key_findings: list[str]
    limitations: list[str]
    future_work: list[str]
    datasets: list[str]
    metrics: list[str]
    abstract_only: bool
    model_version: str | None
    created_at: datetime


class PaperDetailOut(PaperOut):
    # Default None: `Paper` has no `analysis` attribute, so validating from the
    # ORM row must not demand one; the route fills it in.
    analysis: AnalysisOut | None = None


class EvidenceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    section: str | None
    page_number: int | None
    excerpt: str
    # Passed through exactly as stored: the API never upgrades UNVERIFIED (rule 4).
    verification_status: str


class ClaimOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    paper_id: int
    claim_text: str
    claim_type: str | None
    confidence: float | None
    dataset: str | None
    methodology: str | None
    metric: str | None
    evidence: list[EvidenceOut] = Field(default_factory=list)


class RelationOut(BaseModel):
    id: int
    claim_id_a: int
    claim_id_b: int
    claim_a_text: str
    claim_b_text: str
    paper_id_a: int
    paper_id_b: int
    relation_type: str
    confidence: float | None
    explanation: str | None
    # Stored label (POTENTIAL unless the DB says otherwise); never computed here.
    verification_status: str


class BriefOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    mission_id: int
    run_id: int
    content: str
    created_at: datetime


class StopOut(BaseModel):
    run_id: int
    already_stopped: bool
    latency_ms: int
    cancelled_tasks: int
    stuck_tasks: int


# ---------- missions ----------


@router.post("/missions", response_model=MissionOut, status_code=201)
def create_mission(body: MissionIn, request: Request) -> Mission:
    with services(request).session_factory() as s:
        mission = Mission(**body.model_dump())
        s.add(mission)
        s.commit()
        return mission


@router.get("/missions", response_model=list[MissionOut])
def list_missions(request: Request) -> list[Mission]:
    with services(request).session_factory() as s:
        return list(s.scalars(select(Mission).order_by(Mission.id)))


# ---------- papers (read only) ----------


@router.get("/papers", response_model=list[PaperOut])
def list_papers(request: Request, status: str | None = None, limit: int = 100) -> list[Paper]:
    """Newest first. Discarded papers are included on purpose: the library must
    show what was thrown away and why, not only what was kept."""
    limit = max(1, min(limit, 200))  # bounded page size
    with services(request).session_factory() as s:
        stmt = select(Paper).order_by(Paper.id.desc()).limit(limit)
        if status is not None:
            stmt = stmt.where(Paper.status == status)
        return list(s.scalars(stmt))


@router.get("/papers/{paper_id}", response_model=PaperDetailOut)
def get_paper(paper_id: int, request: Request) -> PaperDetailOut:
    with services(request).session_factory() as s:
        paper = s.get(Paper, paper_id)
        if paper is None:
            raise HTTPException(404, "paper not found")
        analysis = s.scalar(select(PaperAnalysis).where(PaperAnalysis.paper_id == paper_id))
        detail = PaperDetailOut.model_validate(paper)
        detail.analysis = AnalysisOut.model_validate(analysis) if analysis else None
        return detail


@router.get("/papers/{paper_id}/claims", response_model=list[ClaimOut])
def paper_claims(paper_id: int, request: Request) -> list[ClaimOut]:
    """Claims of one paper with ALL their evidence, verified or not, so the UI
    can show an honest label next to every quote."""
    with services(request).session_factory() as s:
        if s.get(Paper, paper_id) is None:
            raise HTTPException(404, "paper not found")
        claims = list(s.scalars(select(Claim).where(Claim.paper_id == paper_id).order_by(Claim.id)))
        ids = [c.id for c in claims]
        by_claim: dict[int, list[EvidenceOut]] = {}
        if ids:  # one query for all evidence instead of one per claim
            stmt = select(Evidence).where(Evidence.claim_id.in_(ids)).order_by(Evidence.id)
            for e in s.scalars(stmt):
                by_claim.setdefault(e.claim_id, []).append(EvidenceOut.model_validate(e))
        out = []
        for c in claims:
            item = ClaimOut.model_validate(c)
            item.evidence = by_claim.get(c.id, [])
            out.append(item)
        return out


# ---------- relations (read only) ----------


@router.get("/relations", response_model=list[RelationOut])
def list_relations(
    request: Request, paper_id: int | None = None, limit: int = 100, offset: int = 0
) -> list[RelationOut]:
    limit = max(1, min(limit, 200))  # bounded page size, same cap as papers
    offset = max(0, min(offset, 1_000_000))
    a, b = aliased(Claim), aliased(Claim)
    with services(request).session_factory() as s:
        stmt = (
            select(ClaimRelation, a, b)
            .join(a, a.id == ClaimRelation.claim_id_a)
            .join(b, b.id == ClaimRelation.claim_id_b)
            .order_by(ClaimRelation.id.desc())
            .limit(limit)
            .offset(offset)
        )
        if paper_id is not None:
            stmt = stmt.where(or_(a.paper_id == paper_id, b.paper_id == paper_id))
        return [
            RelationOut(
                id=r.id, claim_id_a=r.claim_id_a, claim_id_b=r.claim_id_b,
                claim_a_text=ca.claim_text, claim_b_text=cb.claim_text,
                paper_id_a=ca.paper_id, paper_id_b=cb.paper_id,
                relation_type=r.relation_type, confidence=r.confidence,
                explanation=r.explanation, verification_status=r.verification_status,
            )
            for r, ca, cb in s.execute(stmt)
        ]


# ---------- runs ----------


@router.post("/runs", response_model=RunOut, status_code=202)
async def start_run(body: RunStartIn, request: Request) -> ResearchRun:
    # async on purpose: Orchestrator.launch needs the running event loop to
    # create its task. 202 because the run continues after we respond.
    svc = services(request)
    with svc.session_factory() as s:
        mission = s.get(Mission, body.mission_id)
        if mission is None:
            raise HTTPException(404, "mission not found")
        if not mission.active:
            raise HTTPException(409, "mission is not active")
        busy = s.scalar(
            select(ResearchRun.id).where(
                ResearchRun.mission_id == body.mission_id,
                ResearchRun.status.not_in(TERMINAL_STATUSES),
            )
        )
        if busy is not None:
            raise HTTPException(409, f"mission already has an active run ({busy})")
    run_id = svc.orchestrator.launch(body.mission_id)
    with svc.session_factory() as s:
        return s.get(ResearchRun, run_id)


@router.get("/runs", response_model=list[RunOut])
def list_runs(request: Request, limit: int = 50) -> list[ResearchRun]:
    limit = max(1, min(limit, 200))  # bounded page size
    with services(request).session_factory() as s:
        stmt = select(ResearchRun).order_by(ResearchRun.id.desc()).limit(limit)
        return list(s.scalars(stmt))


@router.get("/runs/{run_id}", response_model=RunOut)
def get_run(run_id: int, request: Request) -> ResearchRun:
    with services(request).session_factory() as s:
        run = s.get(ResearchRun, run_id)
        if run is None:
            raise HTTPException(404, "run not found")
        return run


@router.get("/runs/{run_id}/events", response_model=list[EventOut])
def run_events(run_id: int, request: Request) -> list[EventOut]:
    svc = services(request)
    with svc.session_factory() as s:
        if s.get(ResearchRun, run_id) is None:
            raise HTTPException(404, "run not found")
    # The UI polls this for the live trace. Messages were redacted when written.
    return [
        EventOut(
            id=e.id, timestamp=e.timestamp, event_type=e.event_type, step=e.step,
            tool_name=e.tool_name, message=e.message, status=e.status,
            duration_ms=e.duration_ms, metadata=e.metadata_json,
        )
        for e in svc.audit.list_events(run_id)
    ]


@router.get("/runs/{run_id}/brief", response_model=BriefOut)
def run_brief(run_id: int, request: Request) -> Brief:
    with services(request).session_factory() as s:
        brief = s.scalar(select(Brief).where(Brief.run_id == run_id))
        if brief is None:
            raise HTTPException(404, "brief not found")
        return brief


@router.post("/runs/{run_id}/stop", response_model=StopOut)
async def stop_run(run_id: int, request: Request) -> StopOut:
    try:
        result = await services(request).kill_switch.stop(run_id, reason="stopped via API")
    except RunNotFound:
        raise HTTPException(404, "run not found") from None
    return StopOut(
        run_id=result.run_id, already_stopped=result.already_stopped,
        latency_ms=result.latency_ms, cancelled_tasks=result.cancelled_tasks,
        stuck_tasks=result.stuck_tasks,
    )
