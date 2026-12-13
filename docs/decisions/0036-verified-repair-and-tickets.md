# 0036 — Verified repair, a seeded-fault loop and tickets that run without a rewind

- **Status:** Proposed
- **Date:** 2026-12-11
- **Deciders:** Torsten, Valeria (to confirm)
- **Affects criteria:** C3, C5, C6, C7; ENV-23, ENV-40–44, ENV-51, ENV-60–64, NFR-06
- **Amends:** ADR 0035 (one call per agent stays; the system now gathers more evidence for that call, checks more of
  its answer, and may ask once more inside a round), ADR 0022 (seeded faults now lead to tests), ADR 0026 (a repair
  round may make up to two follow-up calls).
- **Spec / plan:** `docs/superpowers/specs/2026-12-10-verified-repair-and-tickets-design.md`,
  `docs/superpowers/plans/2026-12-11-verified-repair-and-tickets.md`

## Context

Room booking ran about 18 times. The presentation run was driven by scripts that approved every gate, and it was
rewound with `git reset`. Two analyses of all runs (36 stuck episodes in P4–P6, 71 tickets in P7) found:

- About half of the stuck episodes came from our own environment code (the merge, the skeleton, the fixture, the
  path filter, our prompt examples). The agents could not say so: their only answers were "fixed" or "unsolved".
- The agents could not see the evidence. The repair got a cut-off output; the TestAgent never saw a page, so 9 of
  14 regression tests reproduced nothing (a guessed `/tick`, "08:00" where the form held a full datetime).
- Framework knowledge was missing or repeated in four prompts (a self-built `TestClient`, `TemplateResponse`).
- Seeded faults only measured: survivors in 11–14 of 14 requirements, and nothing acted on them.
- Tickets: P3 raised the same findings every round; disputed marks still sent modules to be rewritten; 21 tickets
  the system filed sat open and never ran; code tickets, P7 design tickets and drift repair never ran on the
  current pipeline.

## Decision

Every agent stays one call (ADR 0035). What changes is what the system gives that call, what it checks afterwards,
and what it does with what is left.

1. **D1 Evidence pack.** Each failing test is re-run alone with `--tb=long --showlocals` and the HTTP requests it
   made (the generated conftest records them); the repair gets the failure sites and that re-run, clipped head and
   tail, per test (`testing/evidence.py`).
2. **D2 Predict and verify.** Each file a repair writes names the tests it will make pass. Right after the round's
   files are written, the system runs every test. A predicted test that did not pass, or one that passed before and
   fails now, goes back with its evidence in one follow-up call, at most twice per round; then the round is judged
   as before. **In place, with the round's snapshot as the undo point.** The spec described a scratch copy; this is
   the small version it allows, and it reuses the existing undo.
3. **D3 Environment fault, no silent refusal.** An agent may name an environment fault (a file it may not change,
   with the failing line quoted from its input). The system accepts it only when the file is outside what agents
   may write and the quote is in what the agent was shown; then the run stops there and the fault is logged to
   `.env-run/environment-faults.jsonl`. Everything the system does not write is said back to the agent with a
   reason; a new module inside `app/` is written and shown as drift.
4. **D4 Seeded-fault loop.** When P5 reaches its gate, the survivors of passing requirements (at most 2 per
   requirement, 12 in all, compare and boolean faults first) go to the TestAgent in one call. It writes a test per
   fault or judges it `equivalent` / `beyond_requirements`. A test is kept only when the system proves it passes on
   the real code and fails with the fault, each in a throw-away copy (`testing/kill.py`); a timeout is not a kill.
   Judged faults leave the denominator. The loop never blocks P5.
5. **D5 One playbook and a tested reference app.** The framework rules live once (`prompts/playbook.md`) with a
   small reference app whose tests pass with the generated conftest; code, test and repair calls all get it.
6. **D6 Page map.** Before tests are written, the system starts the app and reads every page anonymously and once
   per seeded user (logged in through the app's own form): text, forms with preset values and options, links
   (`testing/pagemap.py`).
7. **D7 P6 submits every form and checks page scripts.** Every form on every page is submitted like a browser (one
   cookie jar, preset values kept, logged in with a seeded account); a 5xx or a traceback fails. Inline scripts
   must pass `node --check` (skipped without Node). On its first run it found a crash in our own reference app.
8. **D8 P3 remembers.** A finding the developer applied or dismissed is stored by its kind and the IDs it cites; the
   critic is told, and code drops a repeat. A suspect design element the DesignAgent re-checks and leaves as it is
   loses its mark, with the reason in the ticket history.
9. **D9 Suggestions.** A ticket filed where no step waits on it (today: the DesignAgent's "the requirement is at
   fault") starts as **suggested**: listed apart with Accept and Dismiss, not in the queue. Tickets a repair waits
   on stay open. The `blocked_by` re-queue now has a test.
10. **D10 Ticket-path driver.** `scripts/ticket_paths.py` builds Kaffeekasse to P7 once, saves the state, and drives
    every ticket path from it, approving a gate only when nothing on it failed. Saved state is for testing tickets
    only, never for the final scenarios.

## Consequences

- An agent that cannot fix something says why, with evidence; an environment fault stops the run as a finding, not
  as another round. A resume after such a fault is visible in the run log and in git.
- More test runs per round (the follow-up check, the kill proofs, the page map). They cost seconds each and no
  tokens; the extra calls are bounded (2 follow-ups per round, 1 kill call per P5 pass).
- C7 gets direct evidence: tests proven to catch seeded faults, and a caught share that can rise.
- The playbook is the one place to put a framework lesson; a lesson that only lives in one prompt is a bug.
- Not done here: the live run of the ticket paths with Torsten (plan Task 11, step 6), and the three clean showcase
  runs. Those decide whether the goal "no rewind, no hand fix, no blind approval" holds.

## Alternatives considered

- **Free tool loops for the repair (approach B in the spec).** Rejected again: the cheap model stopped at its caps
  (ADR 0035); the evidence the loop would fetch is now gathered by the system before the call.
- **A scratch copy for each follow-up (D2 as first written).** Deferred: the round's snapshot already gives an undo
  point, and a copy per follow-up doubles the file handling for no new safety.
