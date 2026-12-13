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

## State of the run of 2026-12-12/13

Each project was built once and then took four developer tickets, one of each kind, chosen by probing the running
app, plus the drift showcase (a planned hand edit of the code, after which the design follows the code). Every
step closed and deployed. The developer answered the questions and decided at the gates; nobody edited a generated
artefact by hand, except the planned hand edit of the drift step.

The project was saved before each ticket. When a ticket stopped, the cause was fixed in the environment (with a
regression test, never in the project) and the ticket ran again from the saved state, so each folder holds only the
passes that closed. The environment changed between tickets, never while one ran. `RUN-REPORT.md` lists every
pass, including the ones that stopped.

| Project | Build | Bug | Requirement | Design | Code | Drift |
|---|---|---|---|---|---|---|
| tic-tac-toe | 21 tests | a move without a valid cell after the game ended was not refused (CR-004) | a score line that survives New game (CR-005) | rename GameRepository → GameStore (CR-006, second pass) | one import per name (CR-007, second pass) | CR-008 |
| room booking | 72 tests, 24 requirements | an empty staff form field answered raw 422 JSON (CR-004) | shorter weekend hours 10:00-16:00 (CR-005) | controllers return a result type instead of encoded strings (CR-006) | one helper for a booking's end, no duplicate 2-hour check (CR-008; CR-007 rejected as a design change) | CR-009 |
| departure board | 30 tests | an unknown stop crashed with 500 instead of the 404 page (CR-004) | each departure shows its platform (CR-005) | the classes require their parts, one composition root builds them (CR-006, third pass) | shared helpers in BoardPresenter (CR-007) | CR-008 |

At the end every generated test passes at deployment: tic-tac-toe 37 of 37, room booking 101 of 101, departure
board 44 of 44. What stopped and why is in `docs/report-notes/showcase-findings-2026-12-13.md`.
