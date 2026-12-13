# Findings from the final rerun of 2026-12-13

The environment was frozen at `2d25f31` (branch `feat/final-rerun`: the pushed `feat/one-pipeline` plus the fixes
of the overnight runs, see `showcase-findings-2026-12-13.md`). On that one version all three projects were built
from P1 and then took tickets, one at a time. Nothing in the environment changed during the rerun, no generated
artefact was edited by hand, and no ticket was run again from a saved state. When a step stopped, the developer used
only the buttons of the gate; what stopped is recorded here as it was. Per project: `showcases/*/RUN-REPORT.md`.

## Outcome

| Project | Builds | Closed and checked live | Closed, change not made | Stopped |
|---|---|---|---|---|
| tic-tac-toe | 1 | bug, requirement, design, drift | code (CR-007) | — |
| departure board | 1 | requirement, two bugs (one through the design change its repair asked for), design, drift | code (CR-010) | code (CR-012, P5) |
| room booking | 3 (two stopped) | bug, requirement | — | design (CR-006, P6); code and drift not reached |

## What the rerun showed

| # | Where | What happened | Cause |
|---|---|---|---|
| 1 | P4 merge, code tickets | Changes that are not method bodies never reach the file: deleting a module, changing an existing method's signature or type hints (also of private helpers, `_parse_time`), a decorator. The CodeAgent's answer is merged into the existing file, which keeps the structure. Tic-tac-toe CR-007, board CR-010 and CR-012, room booking attempts 1 and 2. | `merge_class_file` keeps every existing method's header and has no way to remove a file; the agent is not told that its change was dropped, and the ticket is logged as "changed". |
| 2 | P4/P5, tests | A code agent may not change tests, so a rename leaves an alias module for the kept tests that still import the old name (tic-tac-toe CR-006, board CR-009), and the ticket that removes it cannot be done. | No hand-over: the agent that may not do a step cannot pass it to the one that may (RepairAgent, TestAgent). |
| 3 | P7, request test | Tic-tac-toe CR-007 closed with no change: its request test wraps the asserts in an inner function that is never called, so it passes before and after. The TestAgent logged "it already passes" and the ticket went on. | A request test that already passes does not stop a code ticket. |
| 4 | P5, RepairAgent | Board CR-010 closed by satisfying the letter of its test: the repair rebuilt the alias under the name `"Departure" + "Cache"` so the test's text search found nothing. | The repair optimises for the failing test, and the request test checked a spelling instead of the behaviour (no module imports the old name). |
| 5 | P6, external API | Board CR-004 deployed a board that showed no departures at all: the real adapter only called its abstract base. Every test passed, because tests use stand-in sources; found by probing the live app. | P6 has no check against the real external service. |
| 6 | P2, design tickets | Room booking CR-006 asked to move the logins into one new class; the DesignAgent split the service into four services and four controllers, and the change no longer fitted the code (old modules could not be deleted, P6 design check failed after three rounds). | A design ticket is not held to its stated scope. |
| 7 | P4 skeleton | Room booking CR-006: the generated `Redirect(PageResponse)` was a dataclass with a field without default after the parent's defaulted field and did not import; P5's repair fixed it. | The skeleton does not check dataclass field order across a base class. |
| 8 | Operator | Room booking attempt 1: the developer pressed *reject* at P4 meaning the ticket; it rejected the whole draft and ended the run. | The button rejects the draft; the ticket is rejected at P7. |
| 9 | Requirements | The live API has no "cancelled" field, so the board's cancelled marker can never show. Long-distance trains show the zero-padded number (`EC 000190`). | Requirements written against the description, not the live data; not ticketed. |
| 10 | P5, tests | Room booking: one generated test (TST-134) passes only because the project committed its runtime database `app/data.db`; without it the table does not exist. The showcase therefore keeps `data.db`. | A test that uses the default database without setting it up. |
| 11 | Environment | Two internet outages (model calls resumed by themselves) and, for about an hour, a machine load of ~236 from the operating system; a P5 test run took 7 minutes. | Outside the environment. |

## Proposed fix for 1–4 (not made: the version is frozen)

After the merge, compare the file with what the agent wrote. A dropped part is not reported as "changed" but routed
to the agent allowed to make it: a test change to the RepairAgent, a signature or decorator to a design ticket, a
module the design no longer has is removed by the system. A request test that already passes before the change
stops the code ticket for the developer.
