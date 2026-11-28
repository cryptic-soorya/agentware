# SYNAPSE

SYNAPSE is an autonomous research-monitoring agent, built solo for the Agentware hackathon (Research & Study track). You give it a mission (a research question plus keywords). It searches arXiv, decides which papers are relevant, downloads and reads the PDFs, analyses each paper, extracts claims with quoted evidence that it checks against the paper text, and writes a reading brief. It is designed to run unattended, record every action in an audit trail, and be stoppable at any moment.

Read these for detail:

- `docs/AGENT.md` - what the agent does, stage by stage.
- `docs/SAFETY.md` - each safety rule, the file that enforces it, the test that checks it, and the known gaps.
- `plan.md`, `progress.md`, `bugs.md` - scope, honest status, and the bugs we found.

## Status (read this first)

This is a hackathon build, and `progress.md` is the honest source of truth. In short:

- Built and unit-tested: safety gate, kill switch, audit trail, run state machine, arXiv adapter, relevance filter, PDF download and text extraction, paper analysis, claim and evidence extraction with string-match verification, reading brief, a small REST API, and a React frontend.
- Run live (real arXiv, real local model): one small end-to-end run of 2 papers on 2026-11-23, before the claims and brief stages existed. The claims and brief stages have **not yet been run live**; they are tested only with a scripted mock model.
- **Not built:** a live run of claim comparison (COMPARE is built and tested but its thresholds are untuned), a harness that runs the comparator over the eval set, the SAVE and DELIVER stages (stubs), and a Safety Center screen.
- **Wiring caveat (TODO: verify against `backend/app/main.py` when you read this):** at the time of writing, `backend/app/main.py` builds the orchestrator without the real stages, so runs started through the API execute the stub pipeline. The fully wired pipeline is built by `build_orchestrator` in `backend/app/agent/compose.py`, which is what the tests exercise.

## How to run

### Everything with Docker

```
docker compose up --build
```

The backend listens on port 8000; check `http://localhost:8000/health`. The compose file defaults to `MOCK_MODE=true`, so no API key is needed. Data (SQLite database, cached PDFs) lives in a named volume, so it survives restarts. Inside Docker the backend reaches Ollama on your Mac at `host.docker.internal:11434`.

Copy `.env.example` to `.env` to change settings. Note: `docker-compose.yml` forwards only some variables (mock mode, Gemini key and model, local LLM URL and model, database and PDF paths). Budget and allowlist variables are read from the environment when you run the backend outside Docker; extend the compose file if you want to change them inside Docker.

### Backend tests

```
cd backend && .venv/bin/pytest -q
```

(Create the virtual environment first and install `requirements.txt` and `requirements-dev.txt`.) On 2026-11-28 the suite reported `472 passed, 1 skipped` (after merging COMPARE, the API endpoints and the eval scorer).

### Frontend (development)

```
cd frontend && npm install && npm run dev
```

Vite proxies `/api` to `http://localhost:8000` (see `frontend/vite.config.ts`), so start the backend first.

## Mock mode, local model, Gemini

- **Mock mode** (`MOCK_MODE=true`, the default): no model and no key are needed. `build_router` in `backend/app/llm/router.py` uses a deterministic mock provider that returns placeholder text, so the app starts and the pipeline mechanics can be demonstrated. Placeholder text is not real analysis. Tests use scripted mock replies to drive the whole pipeline offline.
- **Local model** (`MOCK_MODE=false`): uses Ollama (default model `qwen3.5:9b`, set by `LOCAL_LLM_MODEL`). This is the only real model provider implemented today (`backend/app/llm/ollama.py`).
- **Gemini:** the Gemini API host is on the model-call allowlist and there are settings for a key and model, but **there is no Gemini provider in the code yet** (`build_router` leaves the remote slot empty; see the docstring in `backend/app/llm/router.py`). Per `progress.md`, the Gemini project we tried had no generation access, and Gemini needs a billing-enabled (paid) project. Using it will cost money; TODO: verify current pricing on Google's site. Both model tiers therefore run on the local model today.

## About the demo (honest disclosure)

The plan (`plan.md` section 11) is a signature demo where the agent finds a newer paper that appears to challenge an older stored claim. It is to be staged by **seeding the library with an older paper and then scanning live arXiv with a back-dated window**, so the agent really discovers the newer paper itself, on real data. That is a staged scenario, not a naturally occurring one, and any demo must say so.

What exists today: the back-dated scan window is **not implemented** (discovery in `backend/app/agent/stages/discovery.py` builds an OR query from the mission keywords and has no date parameter), and claim comparison is not built. So this demo cannot be run yet. TODO: update this section once both exist and the demo has been recorded.

## Repository layout

```
backend/app/   agent/ (orchestrator, safety gate, kill switch, audit, stages)
               sources/ tools/ llm/ analysis/ claims/ briefs/ db/ api/
backend/tests/ pytest suite
frontend/      React + TypeScript (displays what the API returns)
fixtures/      mock arXiv feeds and hostile inputs used by tests
docs/          AGENT.md, SAFETY.md, UI.md
```

## Known limits

See `docs/SAFETY.md`, section "Known gaps", for the full list. The API has no authentication, so it is meant for a single local machine.

## License

TODO: no license file exists yet. The submission checklist in `plan.md` asks for an OSI-approved license; one still has to be chosen and added.
