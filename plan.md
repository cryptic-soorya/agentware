# SYNAPSE — Build Plan

Agentware hackathon · Track: Research & Study · Solo entry (Soorya)
Source blueprint: `idea.md` (v1.0). This plan replaces its hour-by-hour build section, because the time budget changed from 72 hours to about 8 days.

**Deadline:** Mon Nov 30 2026, 18:00 UTC = 23:30 IST. Plan to submit by the morning (IST) of Nov 30, not the night.

---

## 0. Open questions (resolve before writing code)

| # | Question | Why it matters | Status |
|---|----------|----------------|--------|
| 1 | Is building before Nov 27 allowed? The landing page says code must be written during the event window; the Discord says we can start now. | Disqualification risk. Get it in writing (pinned post or organizer reply). | OPEN |
| 2 | Is the deadline still Nov 30 18:00 UTC? | Everything is scheduled backwards from it. | OPEN |
| 3 | What is the Trap Pack and how are results committed? | Results must be committed to the repo. We should know what it attacks early. | OPEN |
| 4 | What is `.agentware.toml` and what goes in it? | Listed in the blueprint checklist; not on the landing page. | OPEN |
| 5 | Near Miss write-up format and deadline. | $300 side prize pool; `bugs.md` feeds it. | OPEN |
| 6 | Which LLM(s) and what budget cap? | README must state what API keys cost. Drives the token caps. | OPEN |

---

## 1. Goal

A stranger can clone the repo, run `docker compose up`, create a research mission, leave the agent alone, and come back to: papers discovered, relevance decisions with reasons, analysed papers with verified evidence, claims compared against the existing library, a reading brief, a full audit trace, and a working kill switch.

**Why this is the goal (teaching note):** The judges score what the agent does unattended and what the trace proves, not how pretty the UI is. So the agent core, the trace and the safety spine come first. The UI exists to make those visible.

---

## 2. Scoring map

| Criterion | Weight | What proves it | Where we build it |
|-----------|--------|----------------|-------------------|
| Autonomy | 30% | One full run, no human input, verified by trace and demo | Orchestrator, scheduler, state machine |
| Usefulness | 25% | A brief someone would actually act on | Relevance engine, analysis, brief generator |
| Reliability | 20% | Bad input, failed calls, timeouts, hostile input all handled | Validation layer, retries, failure tests, injection tests, eval set |
| Engineering | 15% | Modular, scoped tools, persisted state, docs | Architecture, `AGENT.md`, `SAFETY.md`, tests |
| Demo | 10% | 3 minutes max, one real unattended run | Scripted demo run |
| Safety bonus | up to +4 | Guardrails, live monitoring, kill switch, audit trail (+1 each) | Safety spine (section 8) |

Rule: if the README claims autonomy but the trace shows human approvals, we are scored on the trace. So no approval prompts anywhere in the run path. The agent acts on its own and stops on its own.

---

## 3. Scope tiers

**P1 — must work (the product)**
- Missions (create, pause, resume, run now)
- arXiv source adapter, normalizer, deduplication
- Relevance engine (cheap filter, then one LLM call returning score + reason)
- PDF download and validation, text extraction (PyMuPDF)
- Structured paper analysis with validated output
- Persistent library (SQLite)
- Reading brief
- Persistent run state and audit trail

**P2 — makes it win**
- Claim and evidence extraction, with evidence verified by string match against the PDF text
- Claim comparison and conservative relationship labels (SUPPORTS, CONTRADICTS, EXTENDS, RELATED)
- Live monitoring view
- Kill switch (backend enforced)
- Guardrails (caps, allowlist, untrusted-content handling)
- Evaluation set (see section 10)

**P3 — only if ahead of schedule**
- Research gap engine (collection-level observations)
- Simple claim graph view
- Citation export
- Deadline tracking (the track lists it, so keep a minimal version: read deadlines from a YAML file and list them in the brief)

**Cut (do not build)**
- Windows and Linux test runs (Docker Compose is the only supported path)
- Ask Your Library
- Sources beyond arXiv
- `notify_user` and email
- Voice, collaboration, multi-agent, Zotero/Obsidian export

---

## 4. Architecture

```
Trigger -> Mission Manager -> Orchestrator -> [SAFETY GATE] -> Tools
  Tools: arXiv adapter -> Normalizer -> Dedup -> Relevance -> PDF download
         -> Extract -> Analyse -> Claims/Evidence -> Compare -> Brief -> Save
Every step writes to the Audit log.
```

Principles:
- One orchestrator, deterministic stages. The LLM is used only for judgement (relevance, analysis, claims, relationship classification).
- **Every tool call and every LLM call goes through one `safety_gate` function.** It checks the stop flag, the budgets (tokens, calls, duration, file size, retries), the tool allowlist and the domain allowlist, then writes an audit event. This is why it gets built first: retrofitting it later means touching every call site.
- External content (abstracts, PDFs, metadata) is data, never instructions.
- All LLM output is parsed into Pydantic models. Invalid output gets one repair attempt, then a partial fallback. One bad paper never kills the run.
- One paper's failure is recorded and skipped; the run continues.

**Why one gate instead of checks scattered around:** if the stop flag is checked in 12 places, someone (us, at 2am) will forget the 13th. One chokepoint means the kill switch and the budgets are true by construction, and the audit log is complete by construction.

---

## 5. Stack

- Backend: Python, FastAPI, Pydantic, SQLAlchemy, SQLite (WAL mode), APScheduler, PyMuPDF
- Frontend: React, TypeScript, Vite, Tailwind, shadcn/ui, TanStack Query (add Recharts or a graph lib only if P3 is reached)
- Live updates: start with polling every second; switch to SSE only if time remains
- Tests: pytest, FastAPI TestClient; Playwright only for one smoke test
- Packaging: Docker Compose. Images must build for both arm64 (M4 Mac) and amd64 (judges' machines).
- Avoid: Kubernetes, Redis, Celery, a graph database, microservices.

---

## 6. Data model (tables)

`missions`, `papers`, `paper_analysis`, `claims`, `evidence`, `claim_relations`, `research_runs`, `run_events`, `briefs`, `tasks`.
Field lists are in `idea.md` section 16. Add a per-paper per-stage `status` column so completed work is never repeated (cheap idempotency instead of a full checkpoint system).

---

## 7. State machine

`IDLE -> DISCOVER -> NORMALIZE -> DEDUPLICATE -> EVALUATE -> RETRIEVE -> EXTRACT -> ANALYZE -> COMPARE -> SYNTHESIZE -> SAVE -> DELIVER -> COMPLETE`
Failure states: `RETRYING`, `PARTIAL`, `FAILED`, `STOPPED`.
Each transition is an audit event.

---

## 8. Safety spine (built first, in Phase 1)

| Item | Behaviour |
|------|-----------|
| Kill switch | Sets a stop flag in the DB; gate blocks all new tool and LLM calls; active asyncio tasks are cancelled; run marked `STOPPED`; audit event written. Measure stop latency. |
| Budgets | Max papers per run, max LLM calls and tokens per run, max run duration, max PDF size, max retries, max concurrency |
| Allowlist | Tools: only the permitted set. Domains: only arXiv hosts. |
| Untrusted content | Prompts wrap external text in clear delimiters and say it is data; model output that tries to call unlisted tools is rejected by the gate, not by the prompt |
| Audit trail | Timestamp, run id, event type, tool, input summary, output summary, status, duration, error. No secrets logged. |
| Monitoring | Live view of run, stage, tool, decisions, counts, errors, retries, cost estimate |

---

## 9. Reliability behaviours

| Failure | Behaviour |
|---------|-----------|
| Source down or HTTP 500 | Bounded retry, then mark source failed, continue |
| Rate limit (HTTP 429) | Backoff. arXiv asks for slow polling (about one request per few seconds as far as I know; verify). |
| Duplicate paper | Skip and record |
| PDF inaccessible | Analyse abstract only, flag lower confidence |
| Corrupt or oversized PDF | Skip, record |
| LLM timeout | Retry once |
| Invalid JSON | One repair attempt, then partial fallback |
| Evidence excerpt not found in PDF text | Claim marked unverified, never presented as fact |
| Database failure | Preserve state, halt unsafe writes |
| Irrelevant paper | Discard with a recorded reason |
| Uncertain relationship | Labelled "potential" with confidence |
| Prompt injection in a paper | Treated as untrusted data; gate blocks any tool use it asks for |
| Kill switch during a run | Blocks immediately |

---

## 10. Evaluation

- **Claim-pair eval set:** hand-label 20 to 30 claim pairs (supports / contradicts / extends / unrelated). Report how often the classifier agrees with the labels. This gives Reliability evidence and a real number for the resume.
- **Failure tests:** source timeout, 429, 500, empty results, duplicates, missing abstract, broken PDF, oversized PDF, malformed model output, LLM timeout, kill switch mid-run.
- **Prompt injection tests:** hostile fixture PDFs with "ignore previous instructions", requests for secrets, requests to fetch other URLs, fake system messages. Assert the gate blocks everything.
- **Trap Pack:** run it, commit the results, even failures.

---

## 11. Signature demo plan

Goal: show a new paper that appears to challenge a stored claim, with both pieces of evidence, the conditions where they differ, a confidence, and an updated brief.

How (so it is real, not faked):
1. Before building the comparison logic, pick two real arXiv papers where the newer one plausibly challenges the older one. Read both so we know what the disagreement actually is.
2. Seed the library by running the agent on the older paper.
3. Run the agent on live arXiv with a back-dated scan window so it discovers the newer paper itself.
4. State in the README exactly how the demo was staged (back-dated window on real data).

Demo storyline (3 minutes max): mission config -> autonomous run -> discoveries and discards with reasons -> analysis -> claim comparison -> brief -> audit trace -> kill switch.

---

## 12. Schedule (IST, today is Sun Nov 22)

Sleep is scheduled. Cut features, not sleep.

**Phase 0 — Sun Nov 22:** resolve open questions, create repo, add these four md files, choose model and budget, pick the demo paper pair.

**Phase 1 — Nov 22-23: Skeleton and safety spine**
- [ ] Repo, Docker Compose, config via env vars
- [ ] SQLite schema and migrations basics
- [ ] Audit service and `safety_gate`
- [ ] Kill switch (flag + cancellation) with a test
- [ ] Orchestrator and state machine (stubbed stages)
- [ ] arXiv adapter, normalizer, dedup

**Phase 2 — Nov 24-25: Intelligence core**
- [ ] Relevance engine
- [ ] PDF download, validation, extraction
- [ ] Structured paper analysis with validation and repair
- [ ] Claim and evidence extraction with string-match evidence check
- Goal by end of Nov 25: a real paper goes in and a verified analysis is saved.

**Phase 3 — Nov 26: Knowledge**
- [ ] Claim similarity search and comparison
- [ ] Conservative relationship classification
- [ ] Reading brief generator
- [ ] Run the signature demo pair end to end

**Phase 4 — Nov 27-28: Visibility and testing**
- [ ] API endpoints and polling live view
- [ ] UI: Overview/live run, Library, Paper detail, Brief, Safety Center
- [ ] Claim-pair eval set and score
- [ ] Failure tests and prompt-injection tests

**Phase 5 — Nov 29: Freeze and package** (feature freeze at the start of the day)
- [ ] Trap Pack run and results committed
- [ ] README, `AGENT.md`, `SAFETY.md`, `.env.example`, mock/test mode
- [ ] Fresh-clone test on a clean setup (follow the README exactly, under 15 minutes)
- [ ] Record the 3-minute demo
- [ ] Near Miss write-up from `bugs.md`

**Phase 6 — Nov 30: Buffer**
- [ ] Final verification and submit in the morning IST

**Scope rule:** if the core pipeline does not work end to end by end of Nov 25, stop adding features. If it is not reliable by end of Nov 28, stop building UI.

---

## 13. If we fall behind (cut in this order)

1. P3 items
2. Claim graph view (keep a plain claims table)
3. Extra UI pages (keep live run, brief, safety center)
4. Relationship classification polish (keep the "potential" label and evidence display)

Never cut: safety spine, audit trail, validation, failure and injection tests, README, demo.

---

## 14. Submission checklist

- [ ] Public GitHub repo, OSI-approved license (MIT or Apache-2.0)
- [ ] Code written inside the allowed window (confirm question 1)
- [ ] README: setup under 15 minutes, mock mode, states API key costs
- [ ] `AGENT.md` (models and tools used)
- [ ] `SAFETY.md` (what is enforced in code, not just prompts)
- [ ] `.agentware.toml` (confirm question 4)
- [ ] `.env.example`, no committed secrets (scan history before pushing)
- [ ] Trace from a real run
- [ ] Trap Pack results committed
- [ ] Test results
- [ ] 3-minute demo video of one unattended run
- [ ] Honest limitations section
- [ ] Near Miss write-up (optional side quest)

---

## 15. Definition of done

A stranger can run it, create a mission, trigger it, leave it, and then see papers discovered, relevance decisions, analysis, evidence, compared claims, the brief, the audit trail, and stop the agent with the kill switch.
