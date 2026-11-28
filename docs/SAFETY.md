# SAFETY.md - what is enforced in code, and what is not

The 11 rules come from `CLAUDE.md`. For each one this file names where the code enforces it, which test checks it, and how far the claim goes. "Enforced in code" means a backend check that runs regardless of what a prompt says. Honest limits are in "Known gaps" at the bottom; please read them. Paths are relative to the repo root. Tests live in `backend/tests/`.

How the pieces fit: every tool call and model call asks the safety gate (`backend/app/agent/safety_gate.py`) for permission first. The gate checks the run's stop flag and state, the run duration, the allowlists and the budgets, and writes an audit event for every decision. If it cannot write that event, it refuses (fails closed).

## Rule-by-rule

### 1. One safety gate

- Enforced in: `SafetyGate` (`authorize_tool`, `authorize_llm`, `authorize_paper`, `authorize_retry`, `check_pdf_size`, `check_run_active`) in `agent/safety_gate.py`. Tools take the gate in their constructor (`tools/pdf_download.py`, `tools/pdf_extract.py`, `sources/arxiv.py`). Model calls go through `gated_complete` in `llm/provider.py`, and the router (`llm/router.py`) calls only that. The stages are wired with these objects in one place (`agent/compose.py`).
- Tests: `test_safety_gate.py` (tool allowlist, stop flag, budgets, unknown run, audit failure blocks the action); `test_llm_provider.py::test_only_gated_complete_calls_providers` and `test_bad_endpoint_is_blocked_before_the_provider_runs`; `test_orchestrator.py::test_forbidden_tool_in_stage_fails_the_run_and_is_audited`.
- Limit: the guarantee is partly structural (objects are wired so that the only way to a tool or provider is through the gate) and partly one source-scanning test for providers. There is no test that scans all code for a direct `httpx` call. TODO: verify by search before claiming "no code path" in a demo.

### 2. External content is data, never instructions

- Enforced in: `wrap_untrusted` and `build_prompt` in `llm/provider.py` fence external text (abstracts, titles, PDF text) inside delimiters, defuse any fence markers inside it, and put a preamble saying it is data. Every analysis function passes paper text only in `untrusted_text`. The decisive protection is not the prompt: the gate decides from backend state only, so a model asking for a forbidden tool or host is refused (`safety_gate.py`, `ALLOWED_TOOLS` is a code constant).
- Tests: `test_prompt_injection.py` (hostile feed, hostile PDF text, an "obedient" model reply from `fixtures/hostile/model_obeys.json`; asserts every requested action is blocked and audited, hostile text only appears in the untrusted block, fence markers cannot close it, extra tool-call keys in model output are never stored); `test_llm_provider.py::test_untrusted_text_is_fenced_and_fences_inside_are_defused`; `test_claims_extraction.py::test_injection_text_stays_in_untrusted_field_and_is_not_obeyed`; `test_brief_stage.py::test_injection_in_a_title_stays_fenced_data_and_changes_nothing`.
- Limit: these tests use a scripted mock model. They show the pipeline and gate hold when a model obeys a hostile instruction; they have not been tried against real Ollama output (`progress.md`). Fencing reduces risk but is not proof that a real model will ignore injected text; the gate is what makes an obeyed injection harmless for tools and hosts. It cannot stop an injection from changing the wording of a model's analysis or prose.

### 3. All LLM output is validated

- Enforced in: Pydantic models and one-repair-then-fallback logic in `analysis/relevance.py` (falls back to `UNSCORED`), `analysis/paper_analysis.py` and `claims/extraction.py` (salvage valid parts as `PARTIAL`, else `FAILED`), `briefs/generator.py` (template fallback; also rejects prose containing links or absolute claims). Stages catch per-paper failures so one paper never ends the run (`agent/stages/*.py`).
- Tests: `test_relevance.py`, `test_paper_analysis.py`, `test_claims_extraction.py` (`test_invalid_then_valid_repairs_once`, `test_repair_still_invalid_keeps_valid_claims_as_partial`, `test_nothing_salvageable_is_failed`), `test_brief_stage.py` (`test_malformed_model_output_falls_back_to_template_after_one_repair`, `test_prose_with_links_or_absolute_claims_is_rejected`), `test_failure_modes.py` (`test_malformed_model_output_never_crashes_the_run`).
- Limit: validation checks shape and basic bounds, not truth. A well-formed analysis can still be wrong (analysis quality on real papers has not been checked beyond a glance; `progress.md`).

### 4. Evidence must be verified

- Enforced in: `claims/evidence.py` (`verify_excerpt`, `normalize_for_match`) is plain string matching after normalising both sides (Unicode NFKC, rejoin line-break hyphens, collapse whitespace, casefold), with a 20-character minimum so a trivial quote cannot verify. No fuzzy matching. `claims/extraction.py` runs it on every excerpt the model returns, ignoring the model's own opinion. Unverified evidence is stored with its status and never hidden. The brief labels each claim Verified or Unverified (`briefs/generator.py`).
- Tests: `test_evidence.py` (exact quote verifies; paraphrase, one changed number and near-miss do not; too-short excerpts rejected; no text means unverified); `test_claims_extraction.py::test_hallucinated_excerpt_is_stored_unverified_and_claim_not_supported`; `test_brief_stage.py::test_unverified_evidence_is_labelled_and_verified_shows_its_excerpt`.
- Limit: evidence is verified only against synthetic text in tests and has not been run on real extracted PDFs or a real model. For abstract-only papers the excerpt is checked against the abstract (recorded on the evidence row). Page numbers are not recoverable from the stored text, so `evidence.page_number` is empty. A verified quote proves the words are in the paper, not that the claim built on them is right.

### 5. Conservative relationships

- Enforced in: **only partly built.** The brief generator labels any stored relation "potential" with its confidence, and builds its collection-level observations in code so they speak only about the monitored collection, not "nobody has researched this" (`briefs/generator.py`; prose with absolute claims is rejected). The COMPARE stage (`agent/stages/compare.py`, `claims/comparison.py`, `tests/test_compare.py`) downgrades a contradiction to RELATED unless it passes the conditions, confidence and verified-evidence checks. Its thresholds are untuned and it has not run against a real model.
- Tests: `test_brief_stage.py::test_relations_are_labelled_potential_with_confidence`, `test_observations_speak_only_about_the_collection`, `test_prose_with_links_or_absolute_claims_is_rejected`.
- Limit: rule 5 cannot be considered satisfied for contradiction detection until COMPARE is evaluated. A 25-pair synthetic eval set and scorer exist (`fixtures/eval/claim_pairs.json`, `tests/eval_scoring.py`), but no harness has run the comparator over it yet.

### 6. Bounded everything

- Enforced in: `config.py` (every cap must be positive; `max_retries` may be 0); the gate enforces papers per run (`authorize_paper`), LLM calls and tokens (`authorize_llm`, reserved atomically with one `UPDATE ... WHERE count < cap`, then settled to real usage), run duration (`_check_active`), PDF size (`check_pdf_size`, plus streaming abandonment in `tools/pdf_download.py`), and retries (`authorize_retry`). Extraction is capped by pages and characters (`tools/pdf_extract.py`); the feed is capped (`max_feed_bytes`); analysis text is cut at 24,000 characters; claims and excerpts have per-item caps (`claims/extraction.py`).
- Tests: `test_safety_gate.py` (`test_llm_call_cap`, `test_token_cap_blocks_and_does_not_reserve`, `test_settle_replaces_estimate_with_actual`, `test_paper_cap`, `test_pdf_size_cap`, `test_retry_cap`, `test_duration_cap`); `test_config.py::test_zero_or_negative_caps_rejected`; `test_pdf_download.py` and `test_feed_size_cap.py` (streaming caps); `test_pdf_extract.py`; `test_failure_modes.py::test_the_llm_call_budget_ends_the_run_partial_not_failed`.
- Limit: **the concurrency cap is not enforced.** `max_concurrency` exists in `config.py` but nothing reads it; there is no test for it (`progress.md` lists this as a gap). Token counts are an estimate (about 4 characters per token) used to reserve budget, then corrected with the provider's real count. The default caps are starting guesses.

### 7. Kill switch works mid-run

- Enforced in: `agent/kill_switch.py`. Order: set the DB stop flag first (so the gate refuses every new tool and model call immediately), audit `STOP_REQUESTED`, cancel the run's tracked asyncio tasks and wait up to 5 seconds, mark the run `STOPPED`, audit `RUN_STOPPED` with the measured latency. If the audit store is broken it still stops. The orchestrator also checks the gate between stages (`check_run_active`), and stages run blocking work in worker threads so the event loop (and the stop request) stays responsive. API: `POST /api/runs/{id}/stop` in `api/routes.py`.
- Tests: `test_kill_switch.py` (cancels in-flight task, gate blocks after stop, stops with a broken audit store, idempotent, reports a task that ignores cancel); `test_orchestrator.py` (`test_kill_switch_mid_run_stops_and_nothing_overwrites_it`, `test_stop_between_stages_is_noticed_without_any_gated_call`, `test_stopping_a_finished_run_does_not_rewrite_it`); `test_failure_modes.py` (stop during ANALYZE and during a PDF download); `test_api.py::test_stop_endpoint_kills_a_running_run_mid_flight`; `test_prompt_injection.py::test_an_obedient_model_cannot_make_the_stop_flag_irrelevant`.
- Limit: a blocking call already running in a worker thread (an HTTP request or a model call) cannot be interrupted by cancel. The flag guarantees the next call is refused, and calls have timeouts, so such a call is short-lived but not instant (documented in the kill switch module).

### 8. No dangerous capabilities

- Enforced in: the tool list is a code constant, `ALLOWED_TOOLS = {arxiv_search, pdf_download, pdf_extract}`; no shell, email, purchase or delete tool exists. Network access has two separate allowlists, both checked by the gate: tool URLs must be `https` on port 443 with an exact host match in `allowed_domains` (arXiv only); model endpoints must match `llm_allowed_hosts`, where plain http is accepted only for the fixed local hosts in the `LOCAL_LLM_HOSTS` constant (Ollama speaks http). Hostnames are parsed, not substring-matched, so `arxiv.org.evil.com` and `arxiv.org@evil.com` fail. A host on one list gives no access on the other. Redirects are disabled in the PDF downloader and the Ollama client so a redirect cannot leave an approved host. PDF cache file names are sanitised and path-checked so an id like `../../x` cannot write outside the cache.
- Tests: `test_safety_gate.py` (`test_unlisted_tools_blocked_and_audited`, `test_hostile_urls_blocked`, `test_allowlisted_hosts_pass`, `test_allowed_llm_endpoints_pass`, `test_disallowed_llm_endpoints_are_blocked_and_reserve_nothing`, `test_llm_host_gives_no_access_to_tools`); `test_prompt_injection.py::test_a_model_asking_for_a_new_llm_host_is_blocked`; `test_pdf_download.py::test_hostile_external_ids_cannot_escape_the_cache`; `test_arxiv_parse.py` and `fixtures/arxiv/doctype.xml` / `hostile.xml` (XML parsed with `defusedxml`).
- Limit: the gate checks the URL it is given. It does not sandbox the process, so it cannot stop code that bypasses it (see rule 1). `allowed_domains` and `llm_allowed_hosts` are settings, so someone who controls the environment can change them (the tool list and local-host list cannot be changed by environment). The API itself has no authentication (see gaps).

### 9. No secrets

- Enforced in: `agent/audit.py` is the only writer of `run_events` and scrubs every message, tool name, step and nested metadata value before it is stored: the configured Gemini key is removed by value, and secret-shaped strings are removed by regex (`sk-...`, `Bearer ...`, `api_key=...`/`token=...`/`secret=...`/`password=...`). Text is truncated to 500 characters. `agent/compose.py` and `main.py` pass the key to the audit service. `.env` is in `.gitignore`; `.env.example` holds names only. `/health` reports mode, not keys.
- Tests: `test_audit.py` (configured secret redacted including nested metadata, secret-shaped strings, truncation, `test_only_audit_service_creates_run_events`); `test_prompt_injection.py` (secret inside a requested URL or tool name is redacted; audit trail never repeats hostile external text); `test_config.py::test_llm_defaults_two_tiers_and_no_secret_baked_in`. BUG-002 in `bugs.md` records a leak path (model-supplied `tool_name`) that was found and fixed.
- Limit: redaction is pattern-based. A secret in an unusual format, one that is split or encoded, or one the code does not know about will not be caught. Audit messages are also kept free of paper and model text by convention in the stages, which only tests of specific stages check. A scan of the full git history for secrets is still on the submission checklist (`plan.md` section 14); TODO: do and record it.

### 10. No human approval steps in the unattended run path

- Enforced in: structurally. `Orchestrator.launch` creates a run and walks the pipeline with no prompt, confirmation or pause (`agent/orchestrator.py`).
- Tests: `test_orchestrator.py::test_stub_pipeline_completes_unattended_with_full_trace`, `test_compose.py` (an offline run completes with no input).
- Limit: there is no scheduler yet, so "unattended" currently means a run starts from an API call or script and then needs no further input. A recurring trigger (the mission has a `scan_frequency` field) is not implemented. TODO: verify before describing it as scheduled.

### 11. Failures are visible

- Enforced in: errors are written to the audit trail as `ERROR` events and counted on the run (`errors`), and a run with errors ends `PARTIAL` rather than `COMPLETE`. A gate block is audited as `GATE_BLOCK` with its code before the exception is raised. Provider failures are audited in `gated_complete`. If the audit store itself fails, the gate refuses the action, and where an end state cannot be audited it is logged to the process log (`logger.error`) rather than ignored. Every real stage audits its own failures; permanent PDF failures that fall back to the abstract are audited as `DECISION` with status `fallback` and deliberately not counted as errors.
- Tests: `test_failure_modes.py` (source timeout, retries exhausted, 429, empty feed, duplicates, missing abstract, unusable feeds, broken and oversized PDFs, malformed model output, model that always fails, one timeout not stopping other papers); `test_safety_gate.py::test_audit_failure_blocks_the_action`; `test_orchestrator.py` (stage failure ends FAILED, budget block ends PARTIAL). BUG-003 in `bugs.md` records a run that ended `FAILED` with 0 errors, found and fixed.
- Limit: not covered by tests: a database failure during a run, and the concurrency cap. Some failures are visible only in the process log, not the audit trail (when the audit store itself is down).

## Known gaps

These are things a reviewer should assume are not solved.

1. **Concurrency cap not enforced.** `max_concurrency` is a setting with no code reading it. Stages today process papers one at a time, so it has not mattered, but the rule says "bounded everything" and this cap is not a guarantee.
2. **No API authentication.** Anyone who can reach the port can create missions, start runs and stop runs. The Docker setup publishes port 8000. Acceptable only for one local machine; decide on auth before any deployment (`progress.md`, open items).
3. **Redaction is pattern-based** (see rule 9). It lowers the chance of leaking a secret into the audit trail; it does not prove none can leak.
4. **Prompt fencing is not proof.** It is one layer. The protection that actually holds is that the gate decides from backend state. Injection tests used a mock model, not a real one. An injected paper can still bias a model's summary or claim wording; verification (rule 4) limits the damage to evidence, not to the prose.
5. **Nothing here has been run live end to end with claims and brief.** Per `progress.md`: one live run exists (2 papers, local model, before CLAIMS and the brief). Prompt wording, the 1500-token claim cap and the brief prose tier are untuned guesses.
6. **Claim comparison is not built**, so rule 5 (conservative relationships) is only enforced on the display side. The eval set is not started.
7. **API-launched runs may use stub stages.** At the time of writing, `backend/app/main.py` builds the `Orchestrator` without the stages from `compose.py`. TODO: verify; if still true, the wired pipeline runs in tests and scripts but not yet behind the API.
8. **Gate is not a sandbox.** It governs the code paths that ask it. There is no automated check that no other code calls the network; the provider-bypass check is one test (`test_only_gated_complete_calls_providers`).
9. **Kill switch cannot interrupt a call already in flight** in a worker thread; it blocks the next one.
10. **Allowlist settings come from the environment.** The tool list and local LLM host list are code constants; the arXiv domains and remote LLM hosts are settings and could be widened by whoever controls the environment.
11. **Compose forwards only some variables**, so budget and allowlist overrides do not reach the container unless the compose file is extended.
12. **Multi-mission papers.** Papers carry no mission or run id, so with several missions a paper is judged against whichever mission runs first.
13. **Trap Pack, the hackathon's attack suite:** not yet identified or run (`plan.md` open question 3). We do not claim any result against it.
