# SYNAPSE — Major Bugs Tracker

Purpose: a record of the significant bugs we found and fixed, with the *why* and the *how*. This is the raw material for the Near Miss write-up (check the exact format in the hackathon rules), and it is also useful to explain our engineering in interviews.

## What belongs here (and what does not)

**Record a bug only if at least one is true:**
- It changed the agent's behaviour in a way that matters (wrong output, wrong decision, skipped work, repeated work).
- It affected safety (kill switch, budgets, allowlist, untrusted content, audit trail).
- It affected reliability or cost (crashes, hangs, runaway calls or tokens, data loss).
- It was a near miss: it almost shipped, or it was caught by a test or a judge-style attack.
- It took more than about 30 minutes to diagnose, or taught us something non-obvious.

**Do not record:** forgot to activate the venv, typos, missing imports, wrong port, config slips, formatting, and other everyday mistakes.

## How to write an entry

Be specific and honest. Include what we believed, what was actually true, and what we changed so it cannot happen again. Link to the commit and the test that now guards it.

```
### BUG-### — Short, plain title
- Status: Open | Fixed | Won't fix
- Found: YYYY-MM-DD   Fixed: YYYY-MM-DD
- Severity: Safety | Reliability | Correctness | Cost
- Where: file(s) / stage of the state machine
- How it was found: test / demo run / code review / hostile fixture / audit trace
- Symptom: what we saw (include the trace line or output if short)
- Root cause (why it happened): ...
- Why it was a near miss: what could have gone wrong if it had shipped
- Fix (how we fixed it): ...
- Guard: the test, assertion or gate rule that now prevents it (commit hash / test name)
- Lesson: one or two sentences
```

---

## Index

| ID | Title | Severity | Status | Found | Fixed |
|----|-------|----------|--------|-------|-------|
| BUG-001 | Keyword prefilter discarded on-topic papers (plural/hyphen mismatch) | Correctness | Fixed | 2026-11-22 | 2026-11-22 |
| BUG-002 | Audit trail stored model-supplied `tool_name` unredacted | Safety | Fixed | 2026-11-28 | 2026-11-28 |
| BUG-003 | Exhausted source retries ended the run FAILED with 0 errors | Reliability | Fixed | 2026-11-28 | 2026-11-28 |

---

## Bugs

### BUG-001 — Keyword prefilter discarded on-topic papers (plural/hyphen mismatch)
- Status: Fixed
- Found: 2026-11-22   Fixed: 2026-11-22
- Severity: Correctness
- Where: `backend/app/analysis/relevance.py` (`prefilter`), EVALUATE stage logic
- How it was found: a live run of the relevance engine on 5 real arXiv papers with the real local model. All 207 unit tests (written first) were green, because they only used keywords that matched exactly.
- Symptom: 4 of the 5 real papers, all clearly about graph neural networks, were discarded with "no mission keyword appears in the title or abstract" and never reached the model. Example: keyword "graph neural networks" vs title "Graph Neural Network-Based Detection of ...".
- Root cause (why it happened): we believed a case-insensitive substring match was a safe cheap filter. It is not: a plural versus a singular, or a hyphen versus a space, defeats it. Our own tests shared the same blind spot as the code.
- Why it was a near miss: the agent would have silently thrown away most relevant papers on the first real run, with a plausible-looking discard reason, and the brief would have looked "quiet" rather than broken.
- Fix (how we fixed it): normalise both sides (lowercase, split on non-alphanumerics so hyphens become spaces, drop a trailing plural "s"), then match whole words only. Kept deliberately crude, and the prefilter stays weak so the model makes the real call. Known remaining miss: abbreviations such as "GNNs" when the abstract never spells the phrase out.
- Guard: `test_prefilter_tolerates_plurals_and_hyphens` and `test_prefilter_matches_whole_words_only` in `tests/test_relevance.py`, using the real failing titles.
- Lesson: a filter that rejects without asking the model needs a test built from real data, not from strings we typed to match our own code.


### BUG-002 — Audit trail stored model-supplied `tool_name` unredacted
- Status: Fixed
- Found: 2026-11-28   Fixed: 2026-11-28
- Severity: Safety
- Where: `backend/app/agent/audit.py` (`AuditService.record`), called from `SafetyGate._block`
- How it was found: hostile-fixture test where a mock model "obeys" an injection and requests a tool whose name contains a configured secret.
- Symptom: the GATE_BLOCK event kept the secret in its `tool_name` column. `message` and `metadata` were clean.
- Root cause (why it happened): we believed redaction covered the audit trail because it scrubbed the free-text fields. But a blocked request's tool name comes from the model, so it is untrusted text too, and that field was written as-is (also with no length cap).
- Why it was a near miss: the redaction guarantee (rule 9) would have been false for exactly the path an attacker controls, and no test had looked at that column.
- Fix (how we fixed it): `tool_name` and `step` now go through the same scrubber, with a 100-character cap matching the column. Scrubbing happens before truncating so a secret cannot survive by being cut in half.
- Guard: `test_a_secret_inside_a_requested_tool_name_is_redacted_from_the_audit_trail` in `tests/test_prompt_injection.py` (commit 3c98a53).
- Lesson: "scrub the audit trail" has to mean every column that can hold text from outside, not the columns we remembered.

### BUG-003 — Exhausted source retries ended the run FAILED with 0 errors
- Status: Fixed
- Found: 2026-11-28   Fixed: 2026-11-28
- Severity: Reliability
- Where: `backend/app/agent/orchestrator.py` (`_handle_block`)
- How it was found: failure test feeding repeated 429 and 500 responses from the source.
- Symptom: run ended FAILED with `errors == 0`, while a source timeout ended PARTIAL with `errors == 1`.
- Root cause (why it happened): the gate's RETRIES_EXCEEDED block was not in the set of "we hit a limit" codes, so the orchestrator treated a flaky source like a policy breach and never counted the error.
- Why it was a near miss: the failure was audited, so not silent, but a run dashboard would have shown a failed run with zero errors, which looks like a bug in the agent rather than a bad source.
- Fix (how we fixed it): RETRIES_EXCEEDED now ends the run PARTIAL and counts one error, the same as a timeout (plan s9: mark source failed, continue).
- Guard: `test_exhausted_source_retries_end_partial_with_an_error_counted_like_a_timeout` (429 and 500) in `tests/test_failure_modes.py` (commit 0cf908b).
- Lesson: two different failures of the same dependency should end in the same visible state.

---

## Watchlist: failure modes to look for (anticipated, NOT yet observed)

These are risks we expect from the design. They are **not** bugs yet. Test for each one deliberately. If one actually happens, move it to the Bugs section as a real entry with the evidence. Do not count anything on this list as found until we have seen it.

| Risk | What to test | Where it would be guarded |
|------|--------------|---------------------------|
| Prompt injection in a paper makes the agent call a tool or fetch a URL | Hostile fixture PDFs | `safety_gate` allowlists |
| Hallucinated evidence (quoted excerpt not in the paper) | Compare excerpts against extracted text | String-match evidence check |
| Kill switch fires but an in-flight LLM call or download continues | Trigger stop mid-run, measure stop latency | Gate + task cancellation |
| Runaway tokens or cost from a very long PDF or retry loop | Oversized PDF, forced retries | Token, call and size caps |
| One bad paper aborts the whole run | Corrupt PDF, malformed model output | Per-paper error isolation |
| Invalid or partial model JSON is saved as truth | Malformed-response tests | Pydantic validation + repair |
| Re-running a run duplicates papers, claims or downloads | Run the same window twice | Per-stage status + dedup |
| SQLite "database is locked" under concurrent writes | Concurrent stages | WAL mode, bounded concurrency |
| arXiv rate limiting (HTTP 429) causes a failed run | Mock 429 responses | Backoff and bounded retries |
| Different-condition results wrongly labelled CONTRADICTS | Eval set pairs with different datasets | Conservative classification rules |
| Audit log missing events for some code path | Check every gate call has an event | Single gate writes the audit event |
| Secrets leaking into logs or the repo | Secret scan before pushing | Config rules, `.env.example` only |

---

## Near Miss write-up notes

Use this section to collect the story as we go: the 2 or 3 most interesting entries above, in plain language (what we thought, what was true, what we changed, what the trace showed).

- (empty)
