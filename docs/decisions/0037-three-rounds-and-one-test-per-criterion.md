# 0037 — Every loop runs three rounds; one test per acceptance criterion

- **Status:** Proposed
- **Date:** 2026-12-12
- **Deciders:** Torsten, Valeria (to confirm)
- **Affects criteria:** C3, C5, C6, C7; ENV-10, ENV-40–44, ENV-60–64
- **Amends:** ADR 0025 (test plan), ADR 0026 (stopping conditions), ADR 0035 (one call per agent stays),
  ADR 0036 (seeded-fault loop)
- **Discussion:** showcase runs of 2026-12-11 and 2026-12-12; `docs/report-notes/showcase-findings-2026-12-12.md`

## Context

The showcase runs stopped again and again for reasons in our own system, not in the agents' work. The loops had
different round counts (1, 2, 3, 4) for no reason, and several ended on "no progress" or "made it worse", so the
agent that could have fixed a problem never got a second try. A time limit of 180 s cut off healthy long answers.
The test plan wrote up to three tests per requirement and left criteria without a test, while a plan that wrote
every derived case (about 200 tests for tic-tac-toe) added 1.5 % line coverage and 21 failing guesses.

## Decision

1. **Three rounds everywhere.** P1 questions, the P2 and P4 fix attempts, P3 refinement, P5 test repair, P6 deploy
   repair, the P7 bug fix and the seeded-fault loop all run up to three rounds. A round sees what the earlier rounds
   tried and why it did not work. A loop ends early only on success. A round that makes things worse is undone and
   the next round goes on; a provider failure is a round that changed nothing. After three rounds the developer
   decides.
2. **One test per acceptance criterion**, all of them, plus one end-to-end test per requirement through the web app.
   Boundary, negative and unit cases only for a requirement without criteria. Every test the agent writes is
   repaired; none is turned into a bug ticket.
3. **The seeded-fault loop runs in the build and in every ticket**, over the requirements the ticket touched. It
   never blocks: surviving faults are reported and P5 goes on.
4. **A wrong locked request test is written once more.** When the RepairAgent shows that a code ticket's locked test
   checks something the request did not ask for, the TestAgent rewrites it once, seeing the code.
5. **Refinement applies what matters for the app** (`affects_app`) and ends when a round has none; a finding about
   what the code is built from (an operation, a signature, a route) always counts.
6. **Time limit 30 minutes per attempt**, no doubling: the limit only catches a hanging call. An answer cut off at the
   output cap is asked for once more.

## Consequences

- Runs take longer, but stop only where a developer decision is really needed.
- The test count grows with the criteria (tic-tac-toe 39, room booking about 80), not with guesses.
- Test strength no longer falls with every ticket.
- A hanging provider costs up to 30 minutes per attempt; a streamed answer would detect it sooner (not built).

## Alternatives considered

- **Many tests per requirement in several rounds:** measured on tic-tac-toe; more failing guesses than caught
  faults, and the repair call grew past the output cap.
- **Repair answers that replace single functions:** tried and reverted; the trial answer ran to the output cap and
  changed nothing.
