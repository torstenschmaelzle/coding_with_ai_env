# Showcase Projects

Three projects of increasing complexity, each developed end to end **with the environment**:
initial description → requirements → design → code → tests → deployment → ≥ 1 maintenance change.
Chosen in [ADR 0011](../docs/decisions/0011-showcase-projects.md) (Proposed).

| Folder | Size | Project | Maintenance change | Status |
|---|---|---|---|---|
| `small-task-cli/` | small | Task CLI — to-do list with priorities and due dates | bug report: due-date sorting (code + tests path) | not started |
| `medium-room-booking/` | medium (live demo) | HSG room booking — FastAPI + SQLite + simple HTML, booking state machine | CR-001 "rooms can be blocked for exams" + hand-edited code drift | not started |
| `large-departure-board/` | larger | St. Gallen departure board — Swiss transport API, backend + live SSE board, TS frontend | requirement change: favourite stop; failures in `FAILURES.md` | not started |

Each showcase folder contains all generated artefacts plus:
- `RUN-LOG.md` — what the developer typed, which clarifying questions came back, what was changed
  manually, which runs were live or replayed, what failed;
- `QUALITY.md` — the quality rubric (requirements precision, UML correctness, code follows design,
  tests catch mutants, deployment runs);
- the maintenance change request with its diffs and green tests.
