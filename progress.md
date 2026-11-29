# SYNAPSE — Progress

Update this at the end of every working session. Newest entry goes at the top of the log.

**Deadline:** Mon Nov 30 2026, 18:00 UTC = 23:30 IST (aim to submit by the morning, IST)

---

## Status dashboard

| Area | Priority | Status | Notes |
|------|----------|--------|-------|
| Open questions resolved | — | Not started | See `plan.md` section 0 |
| Repo, Docker, config | P1 | Done | Layout, `config.py`, `.env.example`, Dockerfile, compose; builds arm64 + amd64, `/health` verified |
| DB schema | P1 | Done | 10 tables, SQLite WAL + FKs; `create_all` (no Alembic) |
| Audit service | P2 | Done | `agent/audit.py`; redaction + truncation; guard test that only it writes `RunEvent` |
| Safety gate | P2 | Done (v1) | `agent/safety_gate.py`; 35 tests; concurrency cap not yet enforced (needs orchestrator) |
| Kill switch | P2 | Done (core) | `agent/kill_switch.py`; 8 tests; no API endpoint yet (Phase 4) |
| Orchestrator + state machine | P1 | Done (stub stages) | `agent/state.py`, `agent/orchestrator.py`; real stages plug in later |
| arXiv adapter, normalizer, dedup | P1 | Done | `sources/`; built by subagent, verified by me; not yet wired into a stage |
| Relevance engine | P1 | Done (tested, not yet run live end to end) | `analysis/relevance.py` + `stages/evaluate.py`; LLM layer (provider, mock, Ollama, router) done; Gemini blocked on billing |
| PDF retrieval + extraction | P1 | Done (tested, one live paper) | Tools `pdf_download` + `pdf_extract` and stages `stages/fulltext.py` (RETRIEVE, EXTRACT; 23 tests). Not yet composed into a runnable app (no composition root) |
| Paper analysis (validated) | P1 | Done (tested, not yet run live) | `analysis/paper_analysis.py` (12 tests) + `stages/analyze.py` (14 tests). Composed in `agent/compose.py`; offline full run tested, live run not done |
| Claims + evidence (verified) | P2 | Done (tested, not yet run live) | `claims/extraction.py` + `stages/claims.py`; own `RunState.CLAIMS`; prompt wording and 1500-token cap are untuned guesses |
| Claim comparison | P2 | Done (tested, not yet run live) | `claims/comparison.py` + `stages/compare.py` in COMPARE; 19 tests; thresholds (0.2 overlap, 0.6 contradiction confidence) are untuned guesses |
| Reading brief | P1 | Done (tested, not yet run live) | `briefs/generator.py` + `stages/brief.py` in SYNTHESIZE; ranking and labels are code, the model writes prose only; template fallback |
| API | P1 | In progress | `api/routes.py`: missions, runs, events, stop. No endpoints for papers, claims or briefs yet (those stages don't exist). No auth (see open items) |
| UI (live run, library, paper, brief, safety) | P2 | Not started | |
| Eval set (20-30 claim pairs) | P2 | Not started | |
| Failure tests | P2 | Not started | |
| Prompt-injection tests | P2 | Done (mock model) | `test_prompt_injection.py`, `fixtures/hostile/`; not yet tried against real Ollama output |
| Trap Pack run | — | Not started | Need to learn what it is first |
| README / AGENT.md / SAFETY.md | — | Not started | |
| Demo video | — | Not started | 3 minutes max |
| Near Miss write-up | — | Not started | Built from `bugs.md` |

Status values: Not started · In progress · Done · Blocked · Cut

---

## Phase checklist

- [ ] **Phase 0 (Nov 22):** open questions resolved, repo created, model and budget chosen, demo paper pair picked
- [ ] **Phase 1 (Nov 22-23):** skeleton and safety spine
- [ ] **Phase 2 (Nov 24-25):** intelligence core — *checkpoint: a real paper goes in and a verified analysis is saved by end of Nov 25*
- [ ] **Phase 3 (Nov 26):** claim comparison and brief
- [ ] **Phase 4 (Nov 27-28):** UI, eval set, failure and injection tests — *checkpoint: agent reliable by end of Nov 28*
- [ ] **Phase 5 (Nov 29):** freeze, Trap Pack, docs, fresh-clone test, demo recording
- [ ] **Phase 6 (Nov 30):** buffer and submit

---

## Decisions log

| Date | Decision | Why |
|------|----------|-----|
| Nov 22 | Entering the Research & Study track, solo | Best balance of doable and hard; structured sources (arXiv) are more reliable than browser automation |
| Nov 22 | Build the safety gate and kill switch in Phase 1, not Phase 5 | Every tool call must pass through it; retrofitting is error-prone |
| Nov 22 | Docker Compose is the only supported run path; no Windows/Linux CI | Saves about half a day; Docker already gives judges a consistent environment |
| Nov 22 | Poll for live updates first; SSE only if time remains | Looks the same in the demo, much simpler |
| Nov 22 | One LLM call for relevance (score + reason) instead of five sub-scores | Lower cost and complexity; formula can come later |
| Nov 22 | Signature demo uses a back-dated scan window on real arXiv data | Real tool use on real data, with a story we control; documented honestly in the README |

---

## Open items

- **API has no authentication.** Anyone who can reach the port can start or stop runs. Fine for local use (Docker Compose on one machine). If this is ever deployed, decide on auth first. Not built: it is outside the hackathon scope, and CLAUDE.md rule 10 only forbids human approval steps in the *run path*, not auth on the API.
- **Extracted text lives in a `.txt` file beside the PDF** (decided 2026-11-22; `stages/fulltext.py:text_path_for`). ~~Canonical text form for the evidence verifier~~ — DECIDED 2026-11-24, see below.

### 2026-11-29 — Library by mission, token tile fix, startup sweep
- Done: `papers.mission_id` (nullable; the mission that first found the paper), stamped in dedup, exposed in `PaperOut`; `init_db` now runs a small additive `ALTER TABLE` for old databases. Library groups papers by mission (`Library.tsx`). Existing 10 papers backfilled to Mission 1 by hand. Token stat tile shortened (`25.7k`, exact on hover) and made to fit. New `agent/recovery.py`: on backend startup every unfinished run is marked `FAILED` ("interrupted by backend restart") through `transition()`, audited; called from the lifespan hook in `main.py`. `tests/test_recovery.py` (2 tests). 474 pass.
- Decisions: stop logic checked and left alone. The audit trail showed Run 1 and Run 2 were stopped by separate API calls on different days; `KillSwitch.stop()` only touches the run id it is given and skips finished runs. The real fault was orphaned runs (backend restarted mid-run, row stayed "running" for hours, Stop aimed at it). FAILED rather than STOPPED so interrupted runs are not confused with kill-switch stops.
- Known limits: a paper found by two missions is listed only under the first (one row per paper; a many-to-many link would fix it). A run that hangs without a restart is not detected (hang timeout not built).
- Verified: `tsc` and pytest pass. Not eyeballed in a browser; sweep not yet seen on the real DB after a restart.

### 2026-11-29 — UI re-theme: instrument panel (replaces the navy pass below)
- Done: Soorya found the navy/indigo look generic. New palette: warm ink black, bone text, electric cyan accent (`#00e5ff`); green/amber/pink keep their meanings, red still kill-switch only. Square corners, hard 1px borders, faint grid background, corner brackets (`.bracket`), hard offset shadows on buttons, mono uppercase labels, sweeping active stepper (`.scan`), live strip under the top bar while a run is active. Serif kept for reading surfaces only.
- Verified: `tsc -b`, `oxlint` pass. Soorya to review visually. Deviates from idea.md s6 colours (navy/blue) by Soorya's request.

### 2026-11-29 — UI visual pass (match idea.md s6)
- Done: re-themed `index.css` tokens to dark navy + electric blue (`#3d7bff`), added `--font-serif` (system serif, no web fonts), `.eyebrow` and `.glow-accent` helpers. Restyled TopBar (logo mark, segmented nav, blurred sticky bar), RunHeader (mono stat tiles, glowing stepper), RunList, Trace, Brief/PaperDetail/Library (serif reading surfaces, evidence quotes as citations), MissionPanel.
- Decisions: serif only where people read (brief, paper, library titles); mono only for live numbers. Red still only on the kill switch. No new pages or features.
- Verified: `tsc -b`, `oxlint`, `vite build` pass. NOT yet eyeballed in a browser.
- Next: run the demo source and look at it; Safety Center screen still missing.

### 2026-11-28 — UI readability pass
- Done: new `frontend/src/labels.ts` (plain-English names for stages, run/paper status, event types), `Chip.tsx`, `RunHeader.tsx` (pipeline stepper + stat cards). Reworked TopBar, RunList, Trace (activity log, "hide routine steps"), MissionPanel, Library, PaperDetail, Brief copy. Added a non-red `bad` colour (red stays kill-switch only).
- Decisions: labels are display-only renames; unknown backend codes show unchanged. Stepper reads the run's status code, no frontend logic. Kill switch still instant, no confirm.
- Verified: `tsc -b`, `oxlint`, `vite build` pass. NOT yet checked visually in a browser.
- Next: eyeball it against the demo source; Safety Center screen still missing.

### 2026-11-28 — COMPARE stage
- Done: `backend/app/claims/comparison.py` (word-overlap shortlist + one validated model call per pair), `backend/app/agent/stages/compare.py` (papers `CLAIMS_DONE` -> `COMPARE_DONE`), wired in `compose.py`, `tests/test_compare.py` (19 tests). 458 pass.
- Behaviour: library = claims of other papers in the same mission. Relations stored as (a = library claim, b = new claim), always `POTENTIAL` with confidence. Max 10 model calls per paper; the run LLM budget still applies.
- Rule 5 in code: a CONTRADICTS is downgraded to RELATED if the model did not confirm comparable conditions, datasets or metrics differ, confidence < 0.6 or missing, or either claim has no VERIFIED excerpt. The explanation records the downgrade. Mutation-checked: disabling it fails 4 tests.
- Edits to earlier tests: `SmartProvider` and the compose script now answer comparison requests; end-of-run paper stage is `COMPARE_DONE` (was `CLAIMS_DONE`); compose call count 11 -> 14.
- Known limits: pairs judged NONE (or below the 0.3 confidence floor) are not stored, so a later paper may ask about the same pair again (costs a call, never wrong). Gap statements are not built yet (brief). Shortlisting is word overlap only, so paraphrased claims with different vocabulary are missed; embeddings would fix it but add a dependency (ask first).
- Next: live run against Ollama to tune thresholds; API endpoints for claims/relations; UI.

### Decision 2026-11-24 — evidence verification text form (rule 4)

- **The stored `.txt` stays raw** (what pypdf gave us, NULs removed). It is the single source of truth. We never rewrite it. CORRECTION (same day): page numbers can NOT be recovered from it, because the page separator is `"\n\n"`, the same as a paragraph break. `evidence.page_number` stays empty unless the extractor is changed to mark pages.
- **Normalisation happens at compare time, on BOTH sides**, in one function `normalize_for_match(text)` (new file `claims/evidence.py`): Unicode NFKC (turns ligatures like "ﬁ" into "fi"), rejoin words hyphenated across a line break, collapse all whitespace runs to one space, casefold. The excerpt must then be a plain substring of the normalised paper text. No fuzzy matching: a near-miss is UNVERIFIED, not "probably fine".
- **Why not normalise on write:** it would destroy page boundaries and change what the analysis stage already read. **Why not fuzzy match:** it would let a paraphrased or invented quote pass as evidence, which is the exact failure rule 4 exists to stop.
- **Minimum excerpt length** (20 normalised characters, approved by Soorya) so a trivial quote like "the model" cannot "verify" anything.
- **Abstract-only papers:** the excerpt is checked against the abstract and the evidence row records that the source was the abstract. The brief must show it as abstract-level evidence.
- **Status values:** VERIFIED (found) or UNVERIFIED (not found, too short, or no text). Unverified evidence is stored and shown with its badge, never hidden and never presented as fact.
- **Build order:** (1) DONE 2026-11-24: `claims/evidence.py` (`verify_excerpt`, `normalize_for_match`) + `tests/test_evidence.py` (19 tests; 3 mutation checks each failed a test). Not yet wired to anything, and only tested on synthetic text, not on real extracted PDFs; (2) claim extraction logic (one HARD-tier call, Pydantic-validated, one repair, partial fallback); (3) CLAIMS stage + endpoint. Not started.
- ~~`.env.example` missing~~ — recreated 2026-11-23.
- **No paper / claim / brief endpoints.** Blocked on the stages that produce that data (PDF extraction, analysis, claims, brief). Add each endpoint together with its stage so it is never a stub.

---

## Session log

### 2026-11-28 — API wired to the real pipeline + offline mock mode (first end-to-end run)
- Done: `main.py` now uses `build_orchestrator` (reusing its kill switch, audit and session factory) so API/UI runs execute real stages. Mock mode is now fully offline: `sources/offline.py` + `sources/offline_feed.xml` (3 synthetic papers, no PDF links, so each takes the abstract-only fallback) fed through the normal `ArxivClient`; `llm/demo.py` `DemoProvider` gives valid replies per task and quotes the abstract's first sentence as claim evidence so rule 4 really verifies it. `build_router` returns it in mock mode. One test expectation changed on purpose (`test_build_router_mock_mode...` now expects the demo reply). 472 pass, 1 skipped.
- VERIFIED (real server, throwaway DB, mock mode, through the HTTP API): run COMPLETE, 3 found, 3 processed, 0 errors, 14 LLM calls; papers reach `COMPARE_DONE`; claims have VERIFIED abstract evidence; 3 relations stored as RELATED/POTENTIAL 0.5; brief saved (template prose, because the demo model's brief reply is invalid by design; audited as a fallback).
- Why: the first end-to-end attempt hit arXiv rate limiting (timeout, then 429) from this machine; the run degraded visibly to PARTIAL with the error in the trace. Real arXiv is therefore NOT verified through the API yet.
- NOT verified: the UI in a browser (frontend typechecks and lints; screens never opened); a real model (Ollama was not running); kill switch mid-run through the API; Docker with the offline feed (feed is inside `app/`, so it should be copied, not tested).
- Known limits: demo scores, analyses and relations are fixed text, not judgement. The offline feed ignores the query (always the same 3 papers), so keywords that don't match them yield zero kept papers.
- Frontend edits by Soorya (`App.tsx`, `client.ts`, `types.ts`, `PaperDetail.tsx`, `Brief.tsx`) are still uncommitted and were not touched.
- Next: click through the UI against the offline backend; live run on Ollama; discovery date window; eval harness.

### 2026-11-28 — Three parallel sessions merged (API, eval set, docs)
- Done: committed COMPARE, then merged three worktree branches with no conflicts. (1) `GET /api/papers/{id}/claims`, `GET /api/relations`, `GET /api/runs/{id}/brief` (read-only, DB status passed through, never upgraded; 7 tests). (2) `fixtures/eval/claim_pairs.json` (25 synthetic pairs: 6 SUPPORTS, 6 CONTRADICTS, 7 RELATED, 6 NONE) + `tests/eval_scoring.py` (counts false contradictions separately; 7 tests). (3) `README.md`, `docs/AGENT.md`, `docs/SAFETY.md`. 472 pass, 1 skipped.
- Found by the docs session, confirmed by me: `backend/app/main.py:33` builds a bare `Orchestrator`, so runs started through the API use STUB stages. Only `build_orchestrator` (compose.py) runs the real pipeline. **Biggest gap between built and demoable.**
- Also found: discovery has no date window, so the back-dated-scan demo cannot run yet; `max_concurrency` is never read; no Gemini provider; `RETRYING` unused; no scheduler.
- Limits: eval gold labels are author-written, unreviewed, synthetic; no harness runs the comparator over them; eval set has no EXTENDS pairs and uses NONE (not a DB value). API tested on hand-seeded rows only.
- Docs fixed after merge: COMPARE was listed as a stub and the test count was stale.
- Next: (1) `main.py` -> `build_orchestrator`; (2) discovery date window; (3) live Ollama run to tune COMPARE thresholds; (4) eval harness; (5) frontend Brief/claims/Safety screens.

### 2026-11-28 — Claims, brief and adversarial tests (three parallel sessions) + wiring
- Done: three subagent sessions, each in its own git worktree, built (1) claim + evidence extraction, (2) the reading brief, (3) hostile-fixture and failure tests. Merged all three, then wired claims and brief into `compose.py`. 439 tests pass, 0 xfail.
- Decisions: new `RunState.CLAIMS` between ANALYZE and COMPARE (own step in the trace). Brief picks papers by `PaperAnalysis.created_at >= run.started_at` because papers carry no run id. Paper stage `CLAIMS_DONE` is what a compare stage should select on.
- Bugs found and fixed: BUG-002 (audit `tool_name` unredacted), BUG-003 (retries exhausted -> FAILED with 0 errors). See `bugs.md`.
- Not verified: nothing here has run against a real model. Brief prose tier (`SMALL`) and claim prompt are guesses.
- Test gaps (from the adversarial session): no injection tests for compare/brief with hostile claims, no DB-failure or concurrency-cap tests.
- Next: claim comparison stage (COMPARE), then a live end-to-end run on the demo paper pair.

### 2026-11-24 — Frontend: Library, Paper detail, Badge, tabs
- Done: backend `GET /api/papers` (optional `status`, capped page size, discarded papers included on purpose) and `GET /api/papers/{id}` (with its analysis or `null`) in `api/routes.py`, 2 new tests (13 pass in `test_api.py`). Frontend: types and client calls, `Badge.tsx` (Verified / Unverified / Potential), `Library.tsx`, `PaperDetail.tsx`, Run / Library tabs in `TopBar.tsx`, view switching in `App.tsx`. `npm run build` (tsc + vite) and `oxlint` clean.
- Decision: no Brief, claims or Safety Center screen yet. Brief and claims have no backend data (stages not built); building them now would be stubs.
- NOT verified: the new screens were not opened in a browser (only typecheck, build and the API tests); `Badge` is not used anywhere yet (waits for claims); the full backend suite was not re-run, only `test_api.py`.
- Next options: (a) Safety Center from existing run data and events (needs a decision on what it shows); (b) claims + evidence stage, which unlocks Badge and the Brief screen.

### 2026-11-23 — First live end-to-end run
- Done: one real run via `build_orchestrator` (real arXiv, real PDFs, real `qwen3.5:9b` through Ollama, `mock_mode=False`, `max_papers_per_run=2`), using a throwaway script in the scratchpad (not in the repo) and a separate DB. Result: COMPLETE, 2 papers found, 0 errors, both papers ANALYZED, 2 `paper_analysis` rows with `abstract_only` False (so full text was extracted and used), relevance 0.95 and 0.85. The audit trail shows the whole chain (DISCOVER, NORMALIZE, DEDUPLICATE, EVALUATE, RETRIEVE, EXTRACT, ANALYZE, then the stub stages to COMPLETE) with no blocks or errors.
- NOT verified: analysis quality beyond a glance at the first 150 chars of `problem` (not checked against the papers); latency and token use were not measured; only 2 papers, one run, one mission; failure paths (timeouts, bad PDFs) were not exercised live; Docker run not tried; the Gemini path is untested.
- Next options: (a) read the two analyses against the papers to judge quality; (b) claims + evidence extraction (rule 4).

### 2026-11-23 — Composition root (2 parallel sessions)
- Done: `backend/app/agent/compose.py` (`build_orchestrator(settings, *, session_factory, arxiv_client, router)`) merges the discovery, evaluate, fulltext and analyze stage dicts and raises `ValueError` if two factories claim one state. `tests/test_compose.py` (6 tests). Full suite: 329 pass, 1 skipped. Nothing committed yet (ANALYZE work and this are all uncommitted, by Soorya's choice).
- Covered: every real stage is wired; an offline run (fixture feed, mock LLM, fake PDF transport) ends COMPLETE with 3 papers ANALYZED and 3 analyses, text files on disk; a second run adds no duplicates; kill switch mid-run gives STOPPED; merge-collision guard.
- Still stubs: COMPARE, SYNTHESIZE, SAVE, DELIVER. `main.py` still only serves `/health` (composed app not exposed through the API yet).
- NOT verified: a live run (real arXiv, real `qwen3.5:9b`); non-mock router built by `build_orchestrator` itself (tests inject their own router and arXiv client); scripted mock replies depend on stage order; PDF downloader cannot be injected, so tests patch `httpx.Client`.
- Next options: (a) live end-to-end run to watch a paper go from discovery to analysis; (b) claims + evidence extraction (rule 4).

### 2026-11-23 — Frontend Trace polling gap + API smoke test
- Done: `frontend/src/components/Trace.tsx` now refetches events once when the run becomes finished (before, polling stopped at that instant and the last events could be missed; the old comment claimed a final fetch that did not exist). `tsc -b` and `oxlint` clean.
- Smoke test: real backend (mock mode, throwaway DB) behind the Vite proxy. Created a mission, started a run, got all 14 events (RUN_STARTED through RUN_COMPLETED). The stubbed run finishes in about 15 ms, so it is exactly the case where the gap bites.
- NOT verified: the React page rendering in a browser (only the API path was checked); the fix was not exercised against a slow run.
- Next: Badge component + Library/Paper/Brief/Safety Center screens. These need paper and claim endpoints that do not exist yet, so the backend endpoints come first (ask before starting; multi-file).

### 2026-11-23 — ANALYZE stage wired
- Done: `backend/app/agent/stages/analyze.py` (`make_analyze_stage(router, settings)`); `tests/test_analyze_stage.py` (14 tests). 323 pass, 1 skipped.
- Flow: ACTIVE papers at `EXTRACTED` (read `<pdf>.txt`) or `ABSTRACT_ONLY` (abstract) -> `analyze_paper` in a worker thread -> row in `paper_analysis` and stage `ANALYZED`. Oldest first, capped at `max_papers_per_run`. `papers_processed` is not counted here (EVALUATE counts it).
- Decision: saving the analysis and advancing the stage are ONE transaction, with the stage UPDATE guarded by `WHERE stage = <expected>` and run first. Avoids an orphan analysis row (unique `paper_id` would break every re-run) and a duplicate when a paper was moved on elsewhere.
- Failure policy: FAILED -> paper stays, `errors` +1, ERROR audited, retried next run. PARTIAL -> stored, audited with status `partial`, NOT counted in `errors`. EXTRACTED paper with a missing `.txt` -> analyse the abstract, `abstract_only` True, audited as `fallback`, not an error. `GateBlocked` always propagates.
- Test-strength (mutation checks): swallowing `GateBlocked` (2 tests fail), dropping the stage guard (1 fails), treating PARTIAL as failed (1 fails).
- NOT verified: a live run (real papers, real `qwen3.5:9b`) through ANALYZE; analysis quality on real text; `Mission.auto_analyze` is ignored (the stage always runs); the stage is not composed into the app yet (no composition root).
- Next options: (a) composition root so one run uses all real stages, then a live end-to-end run; (b) claims + evidence extraction (the rule 4 string-match check; decide the canonical text form first, see open items).

### 2026-11-23 — Paper analysis logic, `.env.example`, Docker check (3 parallel tracks)
- Done (me): `backend/app/analysis/paper_analysis.py` (`analyze_paper`, `PaperAnalysisModel`, `AnalysisResult`, status OK/PARTIAL/FAILED) and `tests/test_paper_analysis.py` (12 tests). 309 pass, 1 skipped. NOT yet wired: no ANALYZE stage, nothing is written to `paper_analysis`.
- Behaviour: one HARD-tier model call, paper text only in `untrusted_text`, prompt says to leave unknown fields empty. Invalid reply gets one repair (hint has field names only), then salvage of individually valid fields as PARTIAL (needs a valid `problem`), else FAILED. No full text -> `abstract_only`. Text cut at 24,000 chars and flagged `text_truncated` (a guess). Lists capped at 12 items. `GateBlocked` always propagates.
- Test-strength: swallowing `GateBlocked` fails the budget test. My first version of that test used a wrong setting name (`max_llm_calls`, real one is `max_llm_calls_per_run`); pydantic ignored it silently, so the test caught nothing until fixed.
- Done (subagent A, reviewed by me via its report only): `.env.example` recreated, resolves the open item. Its note: compose forwards only some env vars, so budget/allowlist vars take effect outside Docker unless compose is extended.
- Done (subagent B): VERIFIED the Docker image builds, `pypdf 7.1.1` and `defusedxml 0.7.1` import inside it, and `/health` returns ok. Tests ran in a throwaway container (the image has no pytest). Not waited for: the in-container healthcheck turning healthy.
- Next: ANALYZE stage (select `EXTRACTED` -> read `.txt`, or `ABSTRACT_ONLY` -> abstract; write `paper_analysis`; set stage `ANALYZED`; FAILED stays for retry and counts an error).

### 2026-11-22 — RETRIEVE and EXTRACT stages wired
- Done: `backend/app/agent/stages/fulltext.py` (`make_fulltext_stages(downloader, extractor, settings)` returns both stages); `tests/test_fulltext_stages.py` (23 tests). 297 pass, 1 skipped.
- Flow per paper: `EVALUATED` -> `RETRIEVED` (PDF cached, `local_path` set) -> `EXTRACTED` (text saved as `<pdf name>.txt` beside the PDF). Work lists select ACTIVE papers by stage, capped at `max_papers_per_run`; each move is committed at once and guarded by `WHERE stage = <expected>`, so a re-run resumes and a paper advanced elsewhere is not overwritten. `papers_processed` is NOT counted again here (EVALUATE already counts each paper once against the cap).
- Decision (Soorya's "continue" after my recommendation): text goes in a `.txt` file, no schema change.
- Deviation: new paper stage `ABSTRACT_ONLY`. ANALYZE must select `stage == EXTRACTED` (text file exists) or `stage == ABSTRACT_ONLY` (use the abstract, mark the analysis `abstract_only`).
- Failure policy: PERMANENT (no PDF link, 404, not a PDF, over the size cap, hostile/non-allowlisted `pdf_url`, broken/encrypted/no-text PDF) -> `ABSTRACT_ONLY`, audited as a DECISION with status `fallback`, NOT counted in `errors` (it is the designed fallback; counting it would make most runs PARTIAL). TRANSIENT (timeout, retries used up, unexpected crash) -> paper stays put, `errors` +1, ERROR audited, retried next run.
- Decision: `PDF_TOO_LARGE`, `DOMAIN_NOT_ALLOWED` and `RETRIES_EXCEEDED` gate blocks are handled per paper. `pdf_url` comes from an external feed, so one hostile link must be refused (the gate still audits the block) without ending every run. All other gate blocks (stop, budgets, duration) still propagate to the orchestrator.
- Test-strength (mutation checks): swallowing a run-level block in either stage, making domain or retries blocks run-ending, dropping the stage guard, and counting fallbacks as errors each fail a test. The stage-guard mutation initially passed everything; added `test_a_paper_moved_on_during_download_is_not_overwritten`, which now catches it.
- VERIFIED live: both stages on the real Attention paper (real arXiv download, temp DB): `EXTRACTED`, 0 errors, 2,215,244-byte PDF, 39,628 characters, title found, audit trail complete with no PDF text in any message. One paper only.
- NOT verified: runs inside the Docker image (`pypdf` install untested); the whole pipeline end to end (discover -> evaluate -> retrieve -> extract) in one run; behaviour on large, scanned or oddly laid-out PDFs; no composition root wires these stages into the app yet.
- Next options: (a) recreate `.env.example` (small, overdue); (b) rebuild Docker to confirm `pypdf` installs; (c) the composition root so a run uses all real stages; (d) paper analysis (ANALYZE).

### 2026-11-22 — PDF extract tool (second half of PDF retrieval)
- Done: `backend/app/tools/pdf_extract.py` (`PdfExtractor.extract`, `ExtractedText`, `PdfExtractError`); `tests/test_pdf_extract.py` (19 tests); new settings `max_pdf_pages` (80) and `max_extracted_chars` (300,000) in `config.py`; `pypdf~=7.1.1` added to `requirements.txt`. 274 pass, 1 skipped.
- Decision: I took Soorya's "continue with the next" as approval for the `pypdf` dependency (I had asked). Say so if that was not the intent and I will revisit.
- Behaviour: `authorize_tool` first; the stop flag is re-checked between pages so the kill switch reaches a long document; page and character caps, with `truncated` set when a cap cuts the text; a page the parser cannot read is skipped and counted in `pages_failed` (not hidden); broken, empty, missing, encrypted and no-text (scanned) PDFs raise `PdfExtractError`, so the stage can fall back to the abstract. The PDF is only read as text: no script, action or link is followed. NUL characters removed; no other normalisation.
- VERIFIED live: the real Attention paper (`1706.03762v7`, 2.2 MB) gave 15 of 15 pages, 39,628 characters, no truncation, no failed pages, about 0.3 s; title and body text came out correctly. One paper only.
- Test-strength: the mutation check found that removing `authorize_tool` failed nothing (the per-page stop check also catches a stop flag). Added a test that the audit trail holds a `pdf_extract` TOOL_CALL; it now fails under that mutation. Removing the per-page check, the page cap or the encrypted check each fail one test.
- NOT verified: other PDF layouts (two-column text order, math, tables, ligatures) were not inspected beyond this one paper; a real hostile PDF (only a hand-built one with a JavaScript `/OpenAction`); `pypdf` inside the Docker image (requirements changed, image not rebuilt); the 80-page and 300,000-character caps are guesses; extraction time on a very large PDF; an extraction already running in a worker thread cannot be cancelled (only the next page check stops it).
- Next: wire the RETRIEVE and EXTRACT stages (decide where text is stored first, see open items), recreate `.env.example`, rebuild the Docker image to confirm `pypdf` installs.

### 2026-11-22 — PDF download tool (first half of PDF retrieval)
- Done: `backend/app/tools/pdf_download.py` (`PdfDownloader.download`, `fetch_pdf_capped`, `safe_pdf_path`, error classes); `tests/test_pdf_download.py` (25 tests). 255 pass, 1 skipped.
- Behaviour: `authorize_tool` first; body streamed and abandoned at `max_pdf_bytes` (over-cap sizes go through `gate.check_pdf_size`, so the block is audited); `%PDF-` magic-byte check so an HTML error page is never saved as a PDF; 429/5xx retried through `authorize_retry` with backoff; redirects off; file name sanitised from the external id and confirmed inside the cache folder; temp-file-then-rename write; an existing valid file is reused with no network call (idempotent).
- Test-strength: removing `authorize_tool` fails 2 tests; removing the post-fetch size check fails 1.
- VERIFIED live: a HEAD request for `https://arxiv.org/pdf/1706.03762v7` returned HTTP 200, `application/pdf`, with no redirect, so refusing redirects is compatible with arXiv PDF links. Only one paper checked, and headers only (no body downloaded, nothing stored).
- Not done / limits: no stage uses it yet; `Paper.local_path` is not written; page-count and extracted-text caps belong to the extract step; the 20 MB cap is a guess until real sizes are logged; the real fetcher's timeout path is covered only through the fake fetcher.
- Next: Soorya to approve a PDF text library (`pypdf` 7.1.1 is the latest on pip today; not yet checked for fit), then `tools/pdf_extract.py`, then the RETRIEVE and EXTRACT stages.

### 2026-11-22 — API routes + housekeeping
- Done: `backend/app/api/routes.py` (`POST/GET /api/missions`, `POST /api/runs`, `GET /api/runs`, `GET /api/runs/{id}`, `GET /api/runs/{id}/events`, `POST /api/runs/{id}/stop`); `tests/test_api.py`. 230 pass, 1 skipped.
- Behaviour: routes are thin and never call a tool or model, so the API cannot bypass `safety_gate`. One active run per mission (409 otherwise, rule 6); page size capped at 200; input lengths bounded. The stop endpoint uses the same `KillSwitch` instance as the orchestrator (shared via `app.state.services`), which is required for cancel to reach running tasks.
- Housekeeping: first commits made (local only, nothing pushed). `.env` and `backend/.venv` confirmed gitignored.
- Known gaps: no auth (open items); no paper/claim/brief endpoints (stages not built).
- Next options: (a) PDF retrieval + extraction; (b) a 0-papers warning in DISCOVER; (c) temperature control for score flip-flop.

### 2026-11-22 — Live end-to-end test (discover + evaluate)
- Done: no repo code changed. Ran the unit suite (219 pass, 1 skipped; must use `backend/.venv/bin/python`, the system Python has no dependencies and gives 16 collection errors). Then a live run with a throwaway script (real arXiv, real local `qwen3.5:9b`, temp DB, mission keywords "oversmoothing" and "graph neural networks", cap 6 papers).
- Run 1: COMPLETE, 0 errors, about 25 s. 6 papers fetched and stored. The CT-denoising paper was discarded by the prefilter with no model call; the other 5 each made one audited LLM call. Result: 1 kept (0.6), 5 discarded (0.0 to 0.3, each with a specific reason). Run 2 on the same mission: 0 new, 6 duplicates, 0 re-evaluated, so the stages are idempotent. The audit trail showed every tool call, LLM call and decision, with no secrets.
- Finding: each keyword is searched as one exact quoted phrase. A first attempt with the single keyword "graph neural networks oversmoothing" matched nothing, and the run still ended COMPLETE with 0 papers and no warning. By design, but a mission with one long keyword would silently find nothing. A warning on 0 papers found is not built.
- Finding: arXiv results are sorted newest first, not by relevance, so 5 of the 6 papers were off-topic.
- NOT verified: that the 0.6 keep is correct (no labelled set yet); the kill switch mid-run on the live path (unit tests only); Docker and `host.docker.internal` reaching Ollama from the container; Gemini (still blocked on billing, this run was local-only). RETRIEVE through DELIVER are still stubs.
- Next options: (a) PDF retrieval + extraction; (b) a 0-papers warning in DISCOVER; (c) temperature control for score flip-flop.

### 2026-11-22 — EVALUATE stage wired
- Done: `backend/app/agent/stages/evaluate.py` (`make_evaluate_stage(router, settings)`); `tests/test_evaluate_stage.py` (12 tests incl. one through the real orchestrator). 219 pass, 1 skipped.
- Behaviour: work list = ACTIVE papers still at stage `DISCOVERED`, oldest first, capped at `max_papers_per_run`; each goes through `gate.authorize_paper` (this stage is where `papers_processed` is counted), then `assess_relevance` in a worker thread. KEEP -> status ACTIVE; DISCARD -> status DISCARDED; both get stage `EVALUATED`, `relevance_score` and `decision_reason`. UNSCORED (or an unexpected crash on one paper) leaves the paper at `DISCOVERED`, bumps `errors` (so the run ends PARTIAL) and audits an ERROR; the rest continue. Each decision is committed immediately. `GateBlocked` is always re-raised. Audit: one DECISION per paper (message has ids only; the model's reason is in metadata) plus a summary line.
- Test-strength: mutation check showed my first tests did NOT catch a swallowed `GateBlocked` (all my blocks came from outside the `try`). Added `test_a_budget_block_inside_the_model_call_...` which now fails under that mutation. Skipping `authorize_paper` fails the cap test.
- Deviation: new paper stage value `EVALUATED` (dedup's default `DISCOVERED` is the undecided marker). Later stages should select `stage == EVALUATED, status == ACTIVE`.
- Known limits: papers have no run or mission link, so with several missions a paper is judged by whichever runs first. A paper that is permanently UNSCORED is retried every run and keeps using a cap slot (no attempt counter yet), which could starve new papers. Not yet run live end to end (discovery + evaluate on real arXiv with real qwen); the app has no composition root yet (`main.py` only serves `/health`).
- Next options: (a) a live end-to-end script run, discovery + evaluate on real data; (b) PDF retrieval + extraction (the next pipeline stage); (c) temperature control to reduce score flip-flop.

### 2026-11-22 — Relevance engine (pure logic, not yet wired into EVALUATE)
- Done: `backend/app/analysis/relevance.py` (`prefilter`, `RelevanceVerdict`, `assess_relevance`, `Decision` KEEP/DISCARD/UNSCORED, `Source`); `tests/test_relevance.py`. 207 pass, 1 skipped.
- Behaviour: weak keyword prefilter (no keyword in title/abstract -> DISCARD with a recorded reason, no model call; no keywords -> everything passes), then ONE model call (SMALL tier, JSON mode) returning score + reason, validated in Pydantic; one repair attempt (repair is budgeted; the error hint uses field names/types only and the bad reply goes in the fenced block); still invalid or all providers down -> UNSCORED (not keep, not discard, so a re-run can retry). `GateBlocked` always propagates. Missing abstract: judged on title only (prompt says "(no abstract available)"); no confidence penalty yet.
- Rename: `LLMRouter.complete` -> `generate`, because the provider-call guard test (rightly) flagged `.complete(` outside `provider.py`. The guard was not weakened.
- BUG-001 (see `bugs.md`): live run on 5 real papers showed the prefilter discarding 4 on-topic papers (singular/plural, hyphen). Fixed with normalisation + whole-word match, with tests from the real titles.
- LIVE evidence (real `qwen3.5:9b`, 5 real GNN papers, mission "oversmoothing and scalability"): after the fix all 5 reached the model, each scored 0.2 to 0.4 with specific reasons, and a decoy honeybee paper scored 0.0. About 2 to 5 s per call. NOT verified: that these scores are CORRECT (no labelled set yet); the eval set must tell us.
- Observed non-determinism: the same paper scored 0.4 in one run and 0.2 in another. We set no temperature, so scores near the threshold can flip between runs. Not fixed; `LLMRequest` has no temperature field yet.
- Next: wire it into the EVALUATE stage (adapt Paper rows, write `relevance_score`, `decision_reason`, `status`, `stage`; leave UNSCORED undecided; audit every decision; idempotent re-run; count `papers_processed` via the gate).

### 2026-11-22 — LLM task 5: router with failover (local-only for now)
- Decision (Soorya): go local-only while Gemini generation is blocked (billing); build the router now.
- Done: `backend/app/llm/router.py` (`Tier` SMALL/HARD, `LLMRouter`, `AllProvidersFailed`, `NoProviderAvailable`, `build_router`); `tests/test_llm_router.py` (10 tests). 181 pass, 1 skipped.
- Behaviour: SMALL tries local then remote; HARD tries remote then local; unconfigured providers are skipped, so today both tiers run on Ollama. Every attempt goes through `gated_complete` (budgeted and audited). A provider fault triggers failover; a gate block never does. A failover must pass `authorize_retry`, so `MAX_RETRIES=0` means no failover. `build_router`: mock mode -> MockProvider; otherwise Ollama only (remote slot empty on purpose).
- Test-strength: making failover swallow `GateBlocked` fails `test_a_forbidden_endpoint_is_blocked_not_routed_around`. The stop-flag test does NOT catch that mutation (the backup would be blocked by the flag too), so the endpoint test is the real guard.
- Not done: no same-provider retry on a timeout yet (plan s9 says "LLM timeout: retry once"); no `gemini.py`; `gemini_api_key` redaction in the audit service waits for Gemini.
- Open concern: HARD tasks (claim comparison) on `qwen3.5:9b` is untested for quality; the eval set will tell us.
- Next: relevance engine (cheap filter, then one LLM call returning score + reason, validated into a Pydantic model with one repair attempt).

### 2026-11-22 — LLM task 4 (paused): Gemini verification
- VERIFIED live: the key authenticates (`GET /v1beta/models/gemini-3.5-flash-lite` -> HTTP 200). The model exists: version `3.5-flash-lite-07-2026`, 1,048,576 input / 65,536 output token limits, supports `generateContent`, `thinking: true`.
- BLOCKER: `POST :generateContent` returned HTTP 403 PERMISSION_DENIED: "The Gemini API free tier is not available for this project ... set up billing to upgrade to the paid tier". So metadata calls work but generation does not on this key's project. Request shape, auth on generateContent and thinking behaviour are therefore still UNVERIFIED. `gemini.py` is not written; `GEMINI_MODEL` stays blank.
- Found: the key file is the repo-root `.env` (not `backend/.env`); it was world-readable, now `chmod 600`. It is gitignored.
- Decision pending (Soorya): enable billing, try a key from a different AI Studio project, or go local-only and finish Gemini later. README must state Gemini needs a paid project if that is how it ends.
- Docs note: Google's ai.google.dev pages now redirect to aistudio.google.com, and a newer Interactions API exists beside classic generateContent.

### 2026-11-22 — LLM task 3: Ollama provider
- Done: `backend/app/llm/ollama.py` (`OllamaProvider`, `from_settings`), `tests/test_ollama_provider.py` (16 tests incl. one live smoke test, skipped unless `RUN_LIVE_LLM=1`). 171 pass, 1 skipped; the live test passed against real `qwen3.5:9b`.
- VERIFIED against a real local Ollama 0.40.16: `/api/chat` with `stream:false` returns `message.content` plus `prompt_eval_count` / `eval_count`. Both `llama3.2:3b` and `qwen3.5:9b` are installed here.
- Bug found while probing (not a code bug, a model behaviour): without `think:false`, qwen3.5 writes reasoning to `message.thinking`, uses up `num_predict`, and returns EMPTY `content` with `done_reason:"length"`. The provider always sends `think:false` and treats an empty reply as `ProviderError`. Flipping `think` to true makes the payload test fail.
- Decisions: redirects off; error text holds only the status code or exception type, never the response body; missing or invalid token counts fall back to our estimate so accounting never records zero.
- Not verified: how well qwen3.5:9b does on our real tasks (the smoke test only asked for `{"ok": true}`); latency under load (first call loaded the model in about 4s); `host.docker.internal` from inside the container.
- Next: Gemini provider (check the current model ID and request shape first; add `gemini_api_key` to the audit service's secrets), then the router with failover.

### 2026-11-22 — UI direction + LLM task 2: provider interface and mock
- UI: agreed direction saved in `docs/UI.md` (dark Linear-style, calm while reading and dense only in the trace view; always-visible red kill switch with no confirm; fixed Verified / Unverified / Potential badges). Ask Your Library, Research Radar and a claim graph were in Soorya's reference list but are Cut/P3, so they are NOT planned. Nothing is built yet (Phase 4).
- Done: `backend/app/llm/provider.py` (`LLMProvider` protocol, `LLMRequest/LLMResponse`, `ProviderError/ProviderTimeout`, `build_prompt` + `wrap_untrusted`, `gated_complete`, `MockProvider`); `tests/test_llm_provider.py` (11 tests). 155 tests pass; skipping the gate call makes 6 fail.
- Decisions: `gated_complete()` is the only caller of `provider.complete()` (guard test, same idea as the `RunEvent` guard). Untrusted text has its own request field and is fenced once, with any fence markers inside it removed. Calls are synchronous with a timeout, matching how stages already use worker threads. On a provider failure the token reservation is KEPT (a timed-out call may still have cost tokens) and the failure is audited as ERROR then re-raised.
- Limits: token counts are a rough chars/4 estimate until a real provider reports usage. The mock's endpoint is `http://localhost/mock` so it passes the gate; nothing is sent. Fencing lowers prompt-injection risk but does not prove a model obeys it; the gate remains the real defence.
- Next: Ollama provider, then Gemini provider (check the model ID first; also add `gemini_api_key` to the audit service's secrets), then the router with failover.

### 2026-11-22 — Phase 2 prep, LLM task 1: two-tier setup + LLM endpoint allowlist
- Decisions (Soorya): local model `qwen3.5:9b` via Ollama for small tasks, Gemini for hard tasks, each the fallback for the other. CLAUDE.md rule 8 amended (two separate allowlists: tools -> arXiv only; model calls -> LLM hosts only). Soorya will add the Gemini key. Open question 6 is partly settled (models chosen); the per-run budget numbers are still placeholders.
- Done: `config.py` (`gemini_api_key`, `gemini_model` (blank on purpose), `local_llm_url`, `local_llm_model`, `llm_allowed_hosts`); `safety_gate.authorize_llm` now REQUIRES a keyword `endpoint` and blocks with `LLM_ENDPOINT_NOT_ALLOWED` before reserving any budget; `LOCAL_LLM_HOSTS` is a code constant (only localhost, 127.0.0.1 and host.docker.internal may use plain http); `.env.example` and `docker-compose.yml` updated; 15 new tests incl. lookalike hosts, userinfo trick, http/odd-port on the remote host, and "arXiv is not an LLM host". 144 tests pass; disabling the check makes 9 fail.
- Verified: Gemini API host is `generativelanguage.googleapis.com` and the key belongs in the `x-goog-api-key` header (Google API reference), so it never appears in URLs or audit text.
- NOT verified / honest limits: the Gemini model ID and free-tier limits are unchecked (field left blank); `qwen3.5:9b` quality on our tasks is untested; 16 GB RAM may be tight with Docker running; `host.docker.internal` from the container is untested. The fallback is "degrades gracefully", not "never runs out of tokens": the call and token caps still apply.
- Next: provider interface (mock, Ollama, Gemini) behind the gate, then the router with failover, then the relevance engine. Add `gemini_api_key` to the audit service's redaction secrets when wiring the provider.

### 2026-11-22 — Phase 1, task 3: DISCOVER/NORMALIZE/DEDUPLICATE wired + first live run
- Done: `git init -b main` (no commits yet, nothing pushed). `backend/app/agent/stages/discovery.py` (`make_discovery_stages`, `build_query`); `tests/test_discovery_stages.py` (7 tests, fake fetcher). 129 tests pass.
- Behaviour: DISCOVER runs the gated, size-capped search in a worker thread (so the event loop and kill switch stay responsive), audits parsed/skipped counts and duration. A source failure (`ArxivError`) is audited, counted in `errors`, and the run ends PARTIAL with zero papers. A `GateBlocked` is never caught here. NORMALIZE only records the count, because the adapter already normalized while parsing. DEDUPLICATE stores new papers and audits new/duplicate counts. Second run adds nothing (tested).
- Live run (real arXiv, keyword "graph neural networks", 5 results): HTTP 200, 12,931 bytes for 5 entries (about 2.6 KB each, so 50 entries is roughly 130 KB; the 5 MB feed cap is far above need), 5 papers stored, run COMPLETE, full audit trace, no errors. Saved the raw response as `fixtures/arxiv/live_2026-11-22.xml`.
- Verified from the real response: the query URL carries `sortBy=submittedDate&sortOrder=descending`; PDF links are `https://arxiv.org/pdf/<id>vN` (host `arxiv.org`, already allowlisted); extension elements seen are `arxiv:comment` and `arxiv:primary_category`.
- Still NOT verified: the DOI element (none of the 5 papers had one, so `arxiv:doi` is still an assumption), rate limits, the shape of a real 429.
- Known gaps: the paper cap is applied by requesting `min(max_papers_per_run, 50)` results, not through `gate.authorize_paper` (that counts papers processed in later stages). Only the first page is fetched. The thread running the fetch cannot be cancelled mid-request (20s timeout bounds it).
- Next: Phase 1 is functionally complete. Decide open question 6 (LLM + budget), then start the relevance engine (Phase 2).

### 2026-11-22 — Phase 1, hardening task 2: feed size cap
- Done: `fetch_capped()` in `sources/arxiv.py` streams the body and raises `FeedTooLargeError` (an `ArxivError`) once it passes `max_feed_bytes` (new setting, default 5 MB, in `config.py` and `.env.example`). Also refuses early on an oversized `Content-Length`. `FetchResult` gained `size_bytes` so real sizes can be audited. `tests/test_feed_size_cap.py` (5 tests, MockTransport, no network). 122 tests pass.
- Correction: the PDF cap already exists (`max_pdf_bytes`, 20 MB default, checked by the gate on a caller-reported size). What is still missing is a download that stops reading at the cap, plus page and extracted-text caps.
- Not yet done: the discover stage must audit `size_bytes` and the `FeedTooLargeError` failure (open item 3). The 5 MB default is a guess until we see real sizes.
- Next: wire DISCOVER/NORMALIZE/DEDUPLICATE through the gate and run once against live arXiv.

### 2026-11-22 — Phase 1, hardening task 1: defusedxml
- Done: `parse_feed_detailed` now uses `defusedxml.ElementTree.fromstring(forbid_dtd=True)`; the raw-string `<!DOCTYPE` check is gone. Added `defusedxml~=0.7.1` to `requirements.txt` (0.7.1 is the latest version listed by pip today). Two new tests (billion laughs, external entity). 117 tests pass.
- Decision (Soorya approved): take the dependency; parser-level refusal beats string matching.
- Decisions made with Soorya: feed size cap goes in `default_fetch` next (env var, default about 5 MB, a guess to tune from logged sizes). PDF caps are a separate later setting.
- Open item: PDF caps (bytes, pages, extracted text) and the PDF hostnames must be checked against real downloads. Truncated text must be recorded on the paper, not hidden.
- Next: feed size cap in `default_fetch`, then wire DISCOVER/NORMALIZE/DEDUPLICATE.

### 2026-11-22 — Phase 1, tasks 7 and 8: orchestrator + arXiv adapter (parallel)
- Orchestrator (me): `backend/app/agent/state.py` (RunState, ALLOWED_TRANSITIONS table, compare-and-swap `transition()`, terminal states final), `backend/app/agent/orchestrator.py` (injected stages, stubs by default, gate checked between stages, `launch()` tracks the task in the kill switch). Outcomes: COMPLETE, PARTIAL (budget block or errors recorded), FAILED (stage crash / forbidden tool), STOPPED (kill switch; never overwritten). Tests: `test_state.py`, `test_orchestrator.py` (21).
- Edits to earlier files: gate now imports `TERMINAL_STATUSES` from `state.py` (it was missing PARTIAL) and gained `check_run_active`; kill switch no longer rewrites a COMPLETE/FAILED/PARTIAL run to STOPPED.
- arXiv adapter (subagent, independently verified by running the full suite and spot-checking the gate ordering): `backend/app/sources/{schema,arxiv,dedup}.py`, `fixtures/arxiv/*` (incl. one real response, `real_sample.xml`), 30 tests. 115 tests pass in total.
- Adapter decisions: external id stored WITHOUT version suffix (v1 and v2 are the same paper; keeps the unique constraint meaningful). `authorize_tool` runs before the first fetch; `authorize_retry` on each 429/5xx; GateBlocked never swallowed. `default_fetch` uses a 20s timeout and redirects OFF (a redirect could escape the domain allowlist). Page cap of 50 is OUR number, not an arXiv fact.
- Confirmed from the real sample: Atom feed, `<id>` is `http://arxiv.org/abs/<id>vN`, PDF link has `title="pdf"`. NOT verified: DOI element name (`arxiv:doi` assumed; the sample had no DOI), arXiv rate limits, `Retry-After`, the exact shape of a real 429.
- Open items from the subagent's report (none acted on yet):
  1. Hostile XML: parser refuses any `<!DOCTYPE`/`<!ENTITY` as a stopgap. `defusedxml` would be sturdier, but it is a new dependency, so Soorya should decide.
  2. No cap on the feed response body size (rule 6). Add one in `default_fetch`.
  3. The discover stage must audit `ParseResult.skipped` and the dedup counts, and treat `ArxivError` subclasses as a per-run source failure.
  4. `test_arxiv_client.py` imports a helper from `test_safety_gate.py`; move to a shared `conftest.py` when convenient.
- Phase 1 checklist status: all six items now have working code. Still unproven: nothing runs end to end against live arXiv yet (adapter is not wired into the DISCOVER stage).
- Next: decide on the open items above, then wire DISCOVER/NORMALIZE/DEDUPLICATE stages to the adapter, or start Phase 2 (relevance engine).

### 2026-11-22 — Phase 1, task 6: kill switch
- Done: `backend/app/agent/kill_switch.py` (`KillSwitch.track/stop`, `StopResult`, `RunNotFound`), `backend/tests/test_kill_switch.py` (8 tests). 64 tests total pass.
- Behaviour: stop() sets the DB flag first (gate blocks new calls at once), audits STOP_REQUESTED, cancels tracked tasks and waits up to 5s, marks the run STOPPED, audits RUN_STOPPED with `latency_ms`. Idempotent; unknown run raises `RunNotFound`.
- Decisions: fails toward stopping (if audit is broken it logs and still stops; the opposite of the gate, which fails closed). Tasks that ignore cancellation are counted as `stuck_tasks` and audited as ERROR, never hidden.
- Measured: stop latency in tests is well under 1s (in-process, fake tasks). Not yet measured against a real LLM/download, so no latency number should go in the README yet.
- Test-strength note: disabling `cancel()` made only 1 of 8 tests fail, because the gate flag alone also halts a well-behaved gated loop. The two layers cover each other, but the cancel path is guarded mostly by `test_stop_cancels_in_flight_task_and_marks_stopped`.
- Known limit: a blocking call already inside a worker thread cannot be interrupted by cancel(); the next call is blocked by the gate. Tools must use timeouts.
- For the orchestrator task: state transitions must never overwrite a terminal state (STOPPED -> COMPLETE would erase the stop). Build that rule into the state machine and test it.
- Next: orchestrator and state machine (stubbed stages), then arXiv adapter / normalizer / dedup.

### 2026-11-22 — Phase 1, task 5: safety_gate
- Done: `backend/app/agent/safety_gate.py` (`SafetyGate`, `GateBlocked`, `BlockCode`, `ALLOWED_TOOLS`), `backend/tests/test_safety_gate.py` (35 tests). 56 tests total pass.
- What it enforces: run exists and is active, stop flag, run duration, tool allowlist (constant in code: arxiv_search, pdf_download, pdf_extract), domain allowlist (exact hostname, https only, port 443 only), LLM-call and token budgets (atomic reserve via one UPDATE, `settle_llm` swaps estimate for actual), paper cap, PDF size cap, retry cap. Every allow and block is audited.
- Decisions: fails closed (unknown run, terminal run, audit write failure all block). If the audit store is down while blocking, the block still happens and the failure goes to the process log (not silent).
- Verified the tests can fail: temporarily replaced the hostname match with a substring match; 3 hostile-URL tests failed, then restored.
- Known gaps (honest): (1) `max_concurrency` is not enforced yet; it needs the orchestrator's semaphore. (2) The gate does not yet cover DB-write or file-write actions; those aren't tools yet. (3) `PDF too large` is checked on a size the caller reports; the download tool must pass the real size (and should stop reading at the cap).
- Next: kill switch (set flag, cancel active asyncio tasks, mark STOPPED, audit, measure latency) with a mid-run test.

### 2026-11-22 — Phase 1, task 4: audit service
- Done: `backend/app/agent/audit.py` (`EventType` enum, `AuditService.record/list_events`, `AuditError`), `backend/tests/test_audit.py`. 21 tests pass.
- Decisions: redaction is inside the service (configured key by value + common secret patterns, recursive over metadata); text capped at 500 chars; each event committed in its own transaction; a failed write raises `AuditError` so the gate can refuse to proceed.
- Limits to be honest about: redaction is pattern-based, so an unusual secret format not matching the patterns and not equal to the configured key would not be caught. Never put raw external content in audit messages; summarise it.
- Guard test: scans `app/` source and fails if any file other than `audit.py`/`models.py` constructs `RunEvent(`.
- Next: `safety_gate` (stop flag, budgets, tool + domain allowlist, calls the audit service).

### 2026-11-22 — Phase 1, task 3: DB schema
- Done: `backend/app/db/models.py` (10 tables from idea.md s16), `backend/app/db/session.py` (engine with WAL, foreign_keys, busy_timeout; `init_db`), `backend/tests/test_db.py`; added `sqlalchemy~=2.1.9` to requirements. 13 tests pass.
- Decisions / deviations from idea.md s16 (all deliberate):
  - `papers`: added `stage` (idempotency, plan s6), `status`, `decision_reason` (discard reasons must be recorded); unique `(source, external_id)` for dedup.
  - `research_runs`: added `stop_requested` (kill-switch flag in DB, plan s8), `llm_calls`, `tokens_used` (budget tracking).
  - `paper_analysis`: added `abstract_only` flag (PDF-unavailable fallback); unique per paper.
  - `evidence.verification_status` defaults to UNVERIFIED; `claim_relations` defaults to POTENTIAL (rules 4 and 5).
  - `briefs.run_id` unique (one brief per run); `run_events.duration` stored as `duration_ms`.
  - No Alembic: `create_all` is enough for a fresh 8-day build.
- Not yet verified: schema inside Docker (only tested locally). Fine, same code path.
- Next: audit service (the only writer of `run_events`), then `safety_gate`.

### 2026-11-22 — Phase 1, task 2: Docker Compose
- Done: `backend/requirements.txt` (+ `-dev`), `backend/app/main.py` (only `/health`), `backend/Dockerfile` (python:3.12-slim, non-root user), `backend/.dockerignore`, `docker-compose.yml` (backend service, named volume `synapse_data`, healthcheck). Verified: `docker compose up -d --build` -> `/health` returns `{"status":"ok","mock_mode":true}`, container reports healthy; `docker buildx build --platform linux/amd64` succeeds. 7 tests pass.
- Decisions: deps pinned with `~=` to versions actually installed today. No frontend service yet (added in Phase 4).
- Problems: pytest shows a Starlette deprecation warning about `httpx` vs `httpx2` in TestClient. Harmless for now; revisit rather than guess a fix.
- Commands (CLAUDE.md): run `docker compose up --build`; backend tests `cd backend && .venv/bin/pytest -q`.
- Next: DB schema (SQLAlchemy models, SQLite WAL).

### 2026-11-22 — Phase 1, task 1: skeleton and config
- Done: `backend/` package layout (per CLAUDE.md), `backend/app/config.py` (pydantic-settings, all budget caps validated > 0, arXiv-only domain allowlist), `.env.example`, `.gitignore`, `backend/tests/test_config.py` (6 passing). Local venv at `backend/.venv` (pydantic 2.14.4, pydantic-settings 2.16.3, pytest 9.2.0).
- Decisions: `MOCK_MODE` defaults to true so the repo runs without a key. Budget defaults are placeholders until open question 6 (model + budget) is settled. Soorya confirmed verbally that building before Nov 27 is fine as long as nothing is pushed to GitHub (plan.md Q1 still wants this in writing).
- Not a git repo yet; no commits made. Local only, nothing pushed.
- Next: Docker Compose + requirements file, then DB schema, audit service, safety_gate, kill switch, orchestrator, arXiv adapter (one task each).
- Blockers: none.

### 2026-11-22 — Planning
- Reviewed the hackathon site and the Research & Study track requirements.
- Wrote the `idea.md` blueprint (SYNAPSE v1.0).
- Reviewed scope against the new 8-day window; trimmed the UI, cut cross-platform testing, moved the safety spine to the start.
- Created `plan.md`, `CLAUDE.md`, `progress.md`, `bugs.md`.
- **Next:** resolve the open questions in `plan.md` section 0 (especially the early-start rule), then create the repo and start Phase 1.
- **Blockers:** none yet; open questions pending.

<!-- Copy this template for each new session

### YYYY-MM-DD — Short title
- Done:
- Decisions:
- Problems:
- Next:
- Blockers:
-->
