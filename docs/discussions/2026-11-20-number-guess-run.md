# 2026-11-20 — Number Guess run: change handling and maintenance gaps

**Participants:** Valeria (ran the environment end to end on `feat/working-deployment-tickets`, commit
`0868371`, project "Number Guess", run `number-guess-54ac72`; AI tools used: Claude Code, cloud, agentic —
assessment, ADR 0016, fixes on `fix/change-sets`)

## Context

A small CLI game went through P1–P6 and runs. Then a P7 requirement ticket ("make it multiplayer: two people
play in the terminal, each gets their own number …") with "About" left on "(the agent finds it)". Valeria
analysed the event log and the code before reporting; the causes below were confirmed against the code (her
run's files are on her machine).

## Findings

1. **Requirement tickets did nothing.** No target → refused ("CR-002 names no requirement or diagram to
   change"); with a target, one change on one element; impact only one step downstream; nothing recorded on
   the ticket. → ADR 0016 (change sets).
2. **Diagram changes were not checked against the requirements.** "Make it multiplayer" on the use case
   diagram added two use cases while REQ-013, the domain, the classes and the code stayed single-player; drift
   was 0 because it only compares code with classes. → ADR 0016 §5.
3. **Generated tests never ran:** a criterion ending in a quote broke the docstring of test_req_004.py →
   SyntaxError → pytest aborted collection → "0 passed · 0 failed · 2 errors". Fixed (one escaping helper for
   every generated docstring, the code skeleton included).
4. **Gates let broken results through:** P5 approved 29 tests that had not run; P6 was approved with
   "generated tests pass" ✗ — that check had been made non-blocking, against ADR 0015. Fixed.
5. **"The regression test did not run"** — caused by 3: the regression test ran inside the whole test folder.
   Fixed: it runs alone, and pytest's error goes into the ticket.
6. **The game looped forever on EOF** (REQ-011: goodbye + exit 0); the smoke check counted "still running
   after 10 s" as fine although its input had already ended. Fixed: a CLI must end at the end of its input,
   and plays one scripted session from the CodeAgent.
7. **"Try the app"** showed a relative path and `python` (macOS has only python3). Fixed.

## Outcomes

- ADR [0016](../decisions/0016-change-sets.md) proposed (amends 0014 §2–3 and 0015 §2); Q25.
- Fixes 3–7 on `fix/change-sets`, each with a regression test; failure log rows.

## Built (same day)

ADR 0016 and the fixes are on `fix/change-sets`. The run itself needs DeepSeek and could not be repeated in the
cloud session, so it is a scripted scenario (`tests/orchestrator/test_number_guess_scenario.py`): the
single-player game is deployed (with the new scripted-session check), the ticket with no target is assessed
into 2 modified and 2 new requirements (fundamental), and the impact is "8 element(s), 2 code file(s), 1 test
module(s) affected; 6 untouched". The marked items reviewed are 4 requirements; the use case, domain and class
diagrams (rebuilt, Player added, IDs kept) and the sequence diagram (suspect); `game.py`, `player.py` (new),
`game_service.py`; 4 test modules. Then P6 passes and the deployment closes the ticket. The scenario found one
more gap: a file regenerated with the same text kept its approval — fixed.

## Design changes (second assessment)

Valeria: a DESIGN change still does not keep the design consistent. Confirmed: propagation is downstream only
(use cases and domain are never revisited after a class-diagram change); an added class reaches nothing (no
dependents yet); a removed element only gets its references cleaned up; suspect marks are hints, not updates;
the Lakeside pass L1–L5 does not exist. Agreed design → ADR [0017](../decisions/0017-design-change-sets-and-consistency-pass.md):
a design change set (the DesignAgent assesses the change against all views, deltas per view, recorded as a design
ticket with marks and impact), the deterministic consistency pass (L1, L2, L4, L5, coverage) blocking diagram
approval unless accepted with a note, design tickets without a target worked as design change sets.
Requirements stay upstream-only (conflict, never auto-edited). Deviations agreed: one CR per design change set
with cross-view impact; L3 stays the LLM check; "data-only" = entity/dto or `technical`; updates applied as
drafts with "revert" for the whole set; no live run from the cloud session. Q26.

### Built (design changes)

On `feat/design-change-sets`, scripted in `tests/orchestrator/test_design_change_scenario.py` (Number Guess, after
P2 — a change sent back from the code or test gate):

- "Add a Scoreboard class that keeps the best guess count of the session" → the requirements check says *beyond*
  → "make it a requirement change" → P1 shows the new requirement (badge *new*) → after approval the class view
  is traced to it (`design_origin`), the consistency pass sends "Scoreboard is in no component" / "appears in no
  sequence" to deployment and sequences → nothing open at the end, requirements were never edited by the design.
- "Split GameService into GameService and TurnLoop" → no conflict → the assessment names sequences, deployment,
  domain → the play-again sequence goes to TurnLoop, the component contains it, the domain is checked (unchanged)
  → CR-001 (design, developer) with marks on the class diagram, SEQ-002 and the component only; SEQ-001 keeps its
  approval → reviewed one by one → P4: `turn_loop.py` new, `game_service.py` and `main.py` changed, `game.py`
  untouched; their tests rewritten.
- "Revert the whole change" puts model, ticket and marks back as they were.
- A P7 design ticket without a target runs the same change set over the whole design and closes with the next
  deployment.

The scenarios found four gaps the unit tests had not: an operation moved between classes made the patch fail
(the message calling it was not cleaned up), the deployment view's no-op class updates marked unchanged classes,
tests and the entry point that use a changed class were not reached, and the UI could read a half-written
`model.json`. All fixed, each with a test; failure-log rows.

## Open questions

- Q25 in [open questions](../open-questions.md).
