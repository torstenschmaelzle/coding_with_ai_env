# Failure Log

Report and C6 ask for an honest account of what failed and why. Log failures of the *environment's
agents* (and of our process) as they happen.

| Date | Phase (P1–P7) | Showcase | What failed | Why (best guess) | Fix / workaround | Still open? |
|---|---|---|---|---|---|---|
| 2026-11-12 | P2 (renderers) | — (fixture) | `{static}` silently vanished from an operation label; class diagrams crashed with `hyperlinkUnderline false` | PlantUML parses `{…}` in link labels as tooltip; NPE bug in 1.2026.9 | HTML-entity escaping; underline hidden via CSS; regression tests on visible SVG text | no |
| 2026-11-19 | P6 | — (code review) | Smoke test started from the UI probed the environment's own UI on port 8000 instead of the generated app | Prompt suggests 8000 for web apps, the UI listens on 8000 | uvicorn/Docker checks on a free port; other commands fail with "port in use" | no |
| 2026-11-19 | P4/P7 | — (code review) | Drift report empty after a design element was removed; names with spaces/hyphens reported as renamed | Traced symbols were never re-checked; name comparison only dropped underscores | `stale_trace` finding; compare letters and digits only | no |
| 2026-11-19 | all (LLM) | — (code review) | In replay mode an invalid LLM answer and its failed repairs replayed forever; "retry" could not succeed | The cache stored every response before validation | Chains that end invalid are removed from the cache | no |
