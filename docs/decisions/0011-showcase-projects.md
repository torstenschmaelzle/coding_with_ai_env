# 0011 — Showcases: Task CLI, HSG room booking (live demo), St. Gallen departure board

- **Status:** Accepted (2026-11-12)
- **Note:** Amended 2026-12-11: **tic-tac-toe** replaced the Task CLI as the small showcase (a browser game fits the platform the environment generates for). The departure board is built in Python (FastAPI, live page updates) like the rest: the TypeScript frontend through an LLM-fallback adapter was never built, and the grader asked for an all-Python large showcase.
- **Date:** 2026-11-09
- **Deciders:** Torsten, Valeria
- **Discussion:** [2026-11-09 design session](../discussions/2026-11-09-design-session.md) · [implementation plan](../implementation-plan.md)
- **Affects criteria:** C6, C7

## Context

C6 needs three showcases of increasing complexity, each end to end with at least one maintenance change;
the large one should expose the environment's limits.

## Options considered

Proposals from testing/deployment and UX agreed independently on the same three; the grader asked for an
all-Python large showcase and a maintenance change per showcase.

## Decision

- Small: **Task CLI** (to-do list) — maintenance change is a **bug report** (code + tests path).
- Medium (live demo): **HSG room booking** — FastAPI + SQLite + simple HTML; booking state machine; REQ-004 "booking ≤ 2 h" (injected-bug target), BR-002 "cancel ≥ 24 h before start"; CR-001 "rooms can be blocked for exams"; live code-drift demo.
- Large: **St. Gallen departure board** — polls the public Swiss transport API, backend service + live board via SSE; frontend in TypeScript through the LLM-fallback adapter; maintenance change "favourite stop"; failures documented in `FAILURES.md`.
- Additionally: VeloCity case through P1–P3 as a design-quality benchmark against the course reference solution.

## Consequences

- Each showcase folder is its own git repo with all generated artefacts and a `QUALITY.md` rubric.
- If the large showcase falls behind, ship what works plus the failure table — never hide it.
