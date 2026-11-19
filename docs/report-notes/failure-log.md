# Failure Log

Report and C6 ask for an honest account of what failed and why. Log failures of the *environment's
agents* (and of our process) as they happen.

| Date | Phase (P1–P7) | Showcase | What failed | Why (best guess) | Fix / workaround | Still open? |
|---|---|---|---|---|---|---|
| 2026-11-12 | P2 (renderers) | — (fixture) | `{static}` silently vanished from an operation label; class diagrams crashed with `hyperlinkUnderline false` | PlantUML parses `{…}` in link labels as tooltip; NPE bug in 1.2026.9 | HTML-entity escaping; underline hidden via CSS; regression tests on visible SVG text | no |
