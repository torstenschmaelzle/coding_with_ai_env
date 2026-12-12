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
`05-deploy/`, the run's `history/events.jsonl` and the driver's `report.md`.
