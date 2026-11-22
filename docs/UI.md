# SYNAPSE — UI look and feel

Status: agreed direction (2026-11-22). Built in Phase 4. Nothing here is implemented yet.

## Principle

Two states, one design system. The UI is calm while someone reads (library, brief, papers) and becomes dense "mission control" only while a run is active. This resolves "mission control" versus "not cluttered, people use it for research".

## Decisions

| Topic | Decision |
|---|---|
| Mood | Dark, Linear-style: subtle borders, one accent colour, compact type, generous spacing. Density only in the trace view. |
| Home (idle) | Latest brief plus a short "what's new" list. Quiet and editorial. |
| Home (running) | A slim run strip at the top (stage, counts, elapsed). Click it to open the full trace view. |
| Hero for the demo | The live run / trace view. |
| Kill switch | Always visible in the top bar, red, the only red element on screen, one click. No confirm dialog (rule 10: no approval steps; a stop must be instant). |
| Trust cues | Three fixed badges used identically everywhere: green **Verified** (excerpt found in PDF text), amber **Unverified**, grey **Potential** with its confidence. |
| Screens (Phase 4) | Overview/live run, Library, Paper detail, Brief, Safety Center. |

## Rules

- The frontend only displays what the API returns; no business logic.
- Gap statements are about the monitored collection only.
- Nothing on screen claims more than the audit trace shows.

## References (places to look, not verified facts)

- Linear: shell, spacing, density, typography.
- LangSmith and Sentry: trace and failure views.
- Elicit and Scite: papers, findings, evidence display.
- Notion and Perplexity: brief hierarchy and citations.
- Raycast: small interaction polish, shortcuts.

Suggested browse limit: Linear, LangSmith, Elicit first (they decide most screens).

## Not in scope without approval

Ask Your Library (Cut list), Research Radar, and a claim graph view (P3). Fallback for claims is a plain table.
