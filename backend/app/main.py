"""FastAPI entry point.

`/health` reports mode, not secrets, so it is safe to expose and lets Docker
(and the UI) tell whether the backend is alive. Everything else is in
`app/api/routes.py`.

Services are built once in the lifespan hook, not at import time, so importing
this module (for tests) does not create a database file.
"""

from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.agent.audit import AuditService
from app.agent.kill_switch import KillSwitch
from app.agent.orchestrator import Orchestrator
from app.agent.safety_gate import SafetyGate
from app.api.routes import Services, router
from app.config import get_settings
from app.db.session import get_session_factory, init_db, make_engine


def build_services() -> Services:
    settings = get_settings()
    engine = make_engine(settings.database_path)
    init_db(engine)
    factory = get_session_factory(engine)
    # The key is passed so the audit service can scrub it by value (rule 9).
    audit = AuditService(factory, secrets=[settings.gemini_api_key])
    gate = SafetyGate(settings, factory, audit)
    kill_switch = KillSwitch(factory, audit)
    orchestrator = Orchestrator(factory, gate, audit, kill_switch)
    return Services(settings, factory, audit, kill_switch, orchestrator)


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.services = build_services()
    yield


app = FastAPI(title="SYNAPSE", lifespan=lifespan)
app.include_router(router)


@app.get("/health")
def health() -> dict[str, object]:
    settings = get_settings()
    return {"status": "ok", "mock_mode": settings.mock_mode}
