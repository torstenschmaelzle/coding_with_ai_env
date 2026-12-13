# Showcase Projects

Three projects of increasing complexity, each developed end to end **with the environment**:
initial description → requirements → design → code → tests → deployment → maintenance tickets of every kind
(requirement, design, code, bug, drift). Chosen in [ADR 0011](../docs/decisions/0011-showcase-projects.md);
tic-tac-toe replaced the Task CLI as the small project (see the ADR's note of 2026-12-11).

| Folder | Size | Project | What it stresses |
|---|---|---|---|
| `small-tictactoe/` | small | Tic-tac-toe for two players at one computer | game rules, turn and result states |
| `medium-room-booking/` | medium | HSG room booking: students book rooms, staff manage them | booking rules, time, roles |
| `large-departure-board/` | larger | St. Gallen departure board from the Swiss transport API, updating live | external API, live updates, failure handling |

`00-input/` holds the description the run started from. The scenario driver `scripts/ticket_paths.py` runs a
showcase (`scenario --name … --description … --tickets …`); the developer answers the clarifying questions and
decides at the gates, the driver only presses the mechanical buttons. After the final run each folder holds the
generated project: `model/model.json` (requirements, design, tests, traces, tickets), `03-code/`, `04-tests/`,
`05-deploy/`, the project's `history/events.jsonl`, the full run log `history/run-events.jsonl` and the driver's
`RUN-REPORT.md`.

## State of the final rerun of 2026-12-13

All three projects were built from P1 on one frozen version of the environment (`2d25f31`) and then took tickets
chosen by probing the running app, one at a time. Nothing in the environment changed during the rerun, no generated
artefact was edited by hand, and no ticket was run again from a saved state; what stopped is shown as it stopped.
The developer answered the questions and decided at the gates. Each folder holds the project at the commit that
closed its last closed ticket; `RUN-REPORT.md` lists every driver pass and every decision outside the driver, and
`00-input/tickets/` holds every ticket with how it ended.

| Project | Build | Bug | Requirement | Design | Code | Drift |
|---|---|---|---|---|---|---|
| tic-tac-toe | first build | cells like `+4` or `٤` were accepted (CR-004) | score line (CR-005) | rename GameRepository → GameStore (CR-006) | clean-up of the rename: closed, change not made (CR-007) | CR-008 |
| room booking | third build (two stopped at P4/P5) | unbookable starts offered as Free (CR-004) | weekend hours 10:00–16:00 (CR-005) | logins into an AuthService: stopped at P6 (CR-006) | not reached | not reached |
| departure board | first build | board empty after CR-004 (CR-006, fixed through the design change CR-007); unknown stop shown as empty board (CR-008) | line shown as category and number (CR-004, filed as a bug) | rename DepartureCache → BoardCache (CR-009) | remove the alias: closed by working around its test (CR-010); readability: stopped at P5 (CR-012) | CR-011 |

Every closed ticket was checked by hand in the deployed app. What the rerun showed, and why the stops happened, is
in `docs/report-notes/final-rerun-findings-2026-12-13.md`. The overnight runs that led to the frozen version (with
environment fixes between tickets) are described in `docs/report-notes/showcase-findings-2026-12-13.md`.
