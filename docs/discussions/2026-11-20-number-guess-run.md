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

## Open questions

- Q25 in [open questions](../open-questions.md).
