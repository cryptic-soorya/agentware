"""FastAPI entry point.

`/health` reports mode, not secrets, so it is safe to expose and lets Docker
(and the UI) tell whether the backend is alive. Everything else is in
`app/api/routes.py`.

Services are built once in the lifespan hook, not at import time, so importing
this module (for tests) does not create a database file.
"""

from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.agent.compose import build_orchestrator
from app.agent.recovery import sweep_orphaned_runs
from app.api.routes import Services, router
from app.config import get_settings


def build_services() -> Services:
    settings = get_settings()
    # The real pipeline (compose.py), not a bare Orchestrator: a bare one runs
    # stub stages, so a run started from the UI would do nothing real.
    orchestrator = build_orchestrator(settings)
    # Reuse the orchestrator's own audit, kill switch and session factory. The
    # stop endpoint must cancel the tasks THIS orchestrator launched, so a
    # second KillSwitch instance would stop nothing.
    return Services(
        settings,
        orchestrator.session_factory,
        orchestrator.audit,
        orchestrator.kill_switch,
        orchestrator,
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    services = build_services()
    # Before serving any request: nothing is running in a fresh process.
    sweep_orphaned_runs(services.session_factory, services.audit)
    app.state.services = services
    yield


app = FastAPI(title="SYNAPSE", lifespan=lifespan)
app.include_router(router)


@app.get("/health")
def health() -> dict[str, object]:
    settings = get_settings()
    return {"status": "ok", "mock_mode": settings.mock_mode}
