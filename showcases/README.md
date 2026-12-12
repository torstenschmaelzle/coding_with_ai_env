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

## State of the run of 2026-12-12

All three were built in one parallel run (about 2 h 50 min). The developer answered the questions and decided at
the gates; nobody edited a generated artefact by hand, except the planned hand edit of the drift showcase.

| Project | Build P1–P6 | Tickets |
|---|---|---|
| tic-tac-toe | 38 min, deployed | bug, requirement (score), design (result check in its own class), code (mark colours) and a hand edit (drift) all closed and deployed; a suggested rule correction (BR-009) stays open: a ticket cannot change a business rule |
| room booking | 1 h 51 min, deployed (73 tests) | a design change raised by P5 itself (flash messages) closed; no developer tickets yet |
| departure board | 1 h 27 min, deployed (45 tests) | the bug ticket could not be reproduced (a test-import rule blocked the local stand-in server) and the line-filter ticket stopped at P4; the folder holds the last deployed state |

What stopped and why is in `docs/report-notes/showcase-findings-2026-12-12.md`.
