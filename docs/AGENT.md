# AGENT.md - what the SYNAPSE agent does

This describes the agent as it exists in the code, with file paths so each claim can be checked. Where something is planned but not built, it says so. `progress.md` has the running status.

## Summary

For one mission (research question, keywords, relevance threshold) the agent runs a fixed, deterministic pipeline. There is no free-form "agent loop" where a model chooses tools. The orchestrator (`backend/app/agent/orchestrator.py`) walks a list of stages in order; models are used inside stages to score, analyse and write text, and their output is validated. Models cannot invoke tools: the set of tools is a constant in code (`ALLOWED_TOOLS` in `backend/app/agent/safety_gate.py`) and each stage calls only its own tools.

## Run state machine

Defined in `backend/app/agent/state.py` (tests: `backend/tests/test_state.py`).

Happy path, in order (`PIPELINE`):

`IDLE -> DISCOVER -> NORMALIZE -> DEDUPLICATE -> EVALUATE -> RETRIEVE -> EXTRACT -> ANALYZE -> CLAIMS -> COMPARE -> SYNTHESIZE -> SAVE -> DELIVER -> COMPLETE`

Other states: `RETRYING`, `PARTIAL`, `FAILED`, `STOPPED`. `COMPLETE`, `PARTIAL`, `FAILED` and `STOPPED` are terminal and have no exits.

- Legal moves are a table (`ALLOWED_TRANSITIONS`). Any live state may go to `FAILED`, `STOPPED`, `PARTIAL` or `RETRYING`; stages cannot be skipped or run backwards.
- A transition is a compare-and-swap (`UPDATE ... WHERE status = <value just read>`), so a late `COMPLETE` can never overwrite a `STOPPED` (`test_stopped_cannot_be_overwritten_by_complete`, `test_late_complete_cannot_overwrite_a_stop`).
- Every transition is written to the audit trail as `STATE_TRANSITION`.
- `RETRYING` exists in the table, but TODO: verify - the orchestrator does not currently enter it; retries are handled inside the source adapter and the model router (bounded by `max_retries`).

How a run ends (`orchestrator.py`):

| Situation | End state |
|-----------|-----------|
| All stages ran, `errors == 0` | `COMPLETE` |
| All stages ran, `errors > 0` | `PARTIAL` |
| Gate blocks on a budget or duration limit, or source retries exhausted | `PARTIAL` (results so far kept; retries exhausted also counts one error) |
| Any other gate block (for example a forbidden tool) | `FAILED` |
| An exception escapes a whole stage | `FAILED`, error counted and audited |
| Stop flag set / kill switch | `STOPPED`, owned by the kill switch |

## Stages

The stage functions are plain async functions injected into the orchestrator and wired in one place, `backend/app/agent/compose.py` (`build_orchestrator`). Every stage is meant to be idempotent: its work list is "papers at stage X", and a paper moves to the next stage only when its work is saved.

| State | What it does | File |
|-------|--------------|------|
| DISCOVER | Builds an OR query of the mission keywords (quoted phrases) and calls the arXiv adapter via the `arxiv_search` tool, capped at `max_papers_per_run`. A source failure is audited and counted as an error; the run continues with zero papers. | `agent/stages/discovery.py`, `sources/arxiv.py` |
| NORMALIZE | The adapter already normalised entries (whitespace, id without version suffix, dates). This stage only records the count. | `agent/stages/discovery.py` |
| DEDUPLICATE | Stores new papers; a paper from the same source and external id is stored once (unique constraint). | `sources/dedup.py` |
| EVALUATE | Cheap keyword prefilter, then one model call (score plus reason) per paper. Papers below the mission threshold are discarded with a recorded reason. Papers the model could not judge stay undecided and are retried next run. | `agent/stages/evaluate.py`, `analysis/relevance.py` |
| RETRIEVE | Downloads the PDF (tool `pdf_download`) into the cache. | `agent/stages/fulltext.py`, `tools/pdf_download.py` |
| EXTRACT | Extracts text from the PDF (tool `pdf_extract`, `pypdf`) and saves it as a `.txt` beside the PDF. Permanent PDF problems (no link, 404, not a PDF, too big, encrypted, no text) move the paper to the stage `ABSTRACT_ONLY` so analysis can use the abstract. | `agent/stages/fulltext.py`, `tools/pdf_extract.py` |
| ANALYZE | One model call per paper into a validated structure, saved in `paper_analysis`. Text is cut at 24,000 characters and flagged `text_truncated`. | `agent/stages/analyze.py`, `analysis/paper_analysis.py` |
| CLAIMS | One model call per paper extracts claims with quoted excerpts. Each excerpt is checked by string match against the paper text; the verdict is `VERIFIED` or `UNVERIFIED` and both are stored. Own run state, between ANALYZE and COMPARE. | `agent/stages/claims.py`, `claims/extraction.py`, `claims/evidence.py` |
| COMPARE | Shortlists claims from other papers in the same mission by word overlap, then one validated model call per pair (max 10 per paper). Relations are always stored as `POTENTIAL` with a confidence. A CONTRADICTS is downgraded to RELATED unless conditions are confirmed comparable and confidence is at least 0.6 and both claims have VERIFIED excerpts. Thresholds are untuned guesses; not yet run live. | `agent/stages/compare.py`, `claims/comparison.py` |
| SYNTHESIZE | Writes one reading brief per run. Paper selection, reading order and the Verified/Unverified/Potential labels are computed by code; the model writes only short prose, with a template fallback if the model fails or its reply is invalid. | `agent/stages/brief.py`, `briefs/generator.py` |
| SAVE, DELIVER | **Stubs.** They do nothing; only the state transition is audited. | `orchestrator.py` (`stub_stage`) |

Notes a reader should know:

- Papers carry no run id, so EVALUATE judges "every active paper still at stage DISCOVERED" and the brief picks papers whose analysis was saved at or after the run started (`progress.md`, 2026-11-28 entry). With several missions, a paper is judged against whichever mission runs first.
- Per-paper failures are handled inside stages, so one bad paper does not end the run. Transient failures leave the paper where it is, count one error and are retried on the next run.

## Tools

Only these exist, as a code constant in `backend/app/agent/safety_gate.py`:

| Tool | Purpose | Allowed hosts |
|------|---------|---------------|
| `arxiv_search` | Query the arXiv Atom API | `export.arxiv.org`, `arxiv.org` (https only) |
| `pdf_download` | Fetch one PDF into the cache; size-capped while streaming; redirects off | same |
| `pdf_extract` | Read text out of a cached PDF (page and character caps) | none (local file) |

There is no shell, no email, no arbitrary file or network access, and no tool that deletes data.

## LLM tiers

Callers state how hard the task is and never name a model (`backend/app/llm/router.py`). `SMALL` tries the local model first, `HARD` tries the remote model first, and each falls back to the other if it is configured.

| Task | Tier | Where |
|------|------|-------|
| Relevance score + reason | SMALL | `analysis/relevance.py` |
| Paper analysis | HARD | `analysis/paper_analysis.py` |
| Claim and evidence extraction | HARD | `claims/extraction.py` |
| Brief prose | SMALL | `briefs/generator.py` |

Providers actually implemented: `MockProvider` (default, no key) and `OllamaProvider` (local, default model `qwen3.5:9b`). **There is no Gemini provider yet**; `build_router` leaves the remote slot empty, so both tiers currently run on the local model. Every model call goes through `gated_complete` in `backend/app/llm/provider.py`, which asks the gate first, settles the token estimate against real usage afterwards, and audits the call.

Model output is untrusted: each task parses the reply into Pydantic models, makes one repair attempt on an invalid reply, then falls back (relevance becomes `UNSCORED`, analysis and claims keep the valid parts as `PARTIAL`, the brief uses a template).

## Failure behaviour

Each row is covered by a test in `backend/tests/test_failure_modes.py` unless another file is named.

| Failure | Behaviour |
|---------|-----------|
| arXiv timeout, 429, 5xx | Bounded retries with exponential backoff (`sources/arxiv.py`, cap `max_retries`); then the error is audited and counted and the run ends `PARTIAL` |
| Empty feed | Run completes with no model or network work |
| Duplicate papers | Stored once; a second run over the same feed adds nothing |
| Missing abstract, malformed entry | Entry handled without crashing the run (`tests/test_arxiv_parse.py`, `test_failure_modes.py`) |
| Broken, non-PDF or oversized PDF | Fall back to abstract-only analysis; oversize is refused by the gate and audited |
| Malformed model output | One repair, then partial fallback; the run does not crash |
| Model timeout or provider error | Router fails over to the other provider if one exists and a retry is allowed; otherwise the paper stays put, an error is counted and audited |
| LLM-call, token, paper or duration cap | The gate blocks; the run ends `PARTIAL` with results kept |
| Kill switch mid-run | See `docs/SAFETY.md`, rule 7 |
| Audit store unavailable | The gate blocks the action (fail closed) |

Not tested (listed as gaps in `progress.md`): database failure during a run, and the concurrency cap.

## API

`backend/app/api/routes.py`: create and list missions, list papers and paper detail, start a run, list runs, get a run, list its events (the audit trail), and stop a run. A mission may have only one active run at a time (409 otherwise). There are no endpoints yet for claims or briefs, and there is no authentication.

## Observability

Every gate decision, tool call, model call, state change, per-paper decision, error and stop is a row in `run_events`, written only by `backend/app/agent/audit.py`. Messages carry ids, counts and codes rather than paper text. See `docs/SAFETY.md` for what is redacted and its limits.
