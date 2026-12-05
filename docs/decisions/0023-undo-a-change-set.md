# 0023 — Undo a change set: back to the commit before the ticket, as a new commit

- **Status:** Proposed
- **Date:** 2026-12-02
- **Deciders:** Torsten, Valeria (to confirm)
- **Discussion:** [2026-12-01 W4 plan](../discussions/2026-12-01-w4-plan.md)
- **Affects criteria:** C2, C3; ENV-60, ENV-62, NFR-05; builds on [ADR 0006](0006-design-model-as-source-of-truth.md),
  [ADR 0015](0015-working-deployment-tickets-and-reproduce-first.md)

## Context

Every change after deployment is a ticket (ADR 0015) and every approved step is a git commit in the project folder
(ADR 0006). A change set that turns out wrong could only be fixed forward with another ticket. W4 #5: undo a change
set through the gate commits — without rewriting history, and refused when later work depends on it. The commits did
not say which ticket they belonged to.

## Options considered

1. **`git revert` of the ticket's commits** — exact inverse per commit, but conflicts on the model JSON as soon as
   anything else touched it, and the ticket records themselves would be reverted.
2. **Reset the branch to before the ticket** — simple, but rewrites history (the record of what happened is lost).
3. **Restore the tree of the commit before the ticket's first commit, as a new commit** — every commit made for a
   ticket carries a `Ticket: CR-…` trailer; the undo finds the base, restores model, code, tests and deployment to it
   (`git read-tree --reset -u`), keeps the ticket records of now, marks the ticket `undone` and commits.

## Decision

Option 3.

- `ArtefactStore.commit(…, ticket=)` writes the trailer; the orchestrator passes the ticket being worked on, and the
  close commit lists every ticket it closes.
- Only a **closed** ticket can be undone. Walking back from HEAD: commits of the ticket are collected; commits of
  tickets already undone are passed over (their content is gone already); **any other commit on top refuses the
  undo**, naming it — undo the later change first. So CR-002 then CR-001 works; CR-001 under CR-002 does not.
- After the undo the run goes to P6: the restored version has to pass the deployment check again (that re-check is
  tagged with the undone ticket, so a later undo passes over it).
- P7 shows "Undo CR-…" on closed tickets (with a confirmation); a refusal is shown at the gate.

## Consequences

- History is never rewritten: the ticket's commits stay in `git log`, the undo is one more commit.
- Projects worked on before this change have no trailers: their tickets cannot be undone (the refusal says so).
- Undo is all-or-nothing per ticket; partial undo is a new ticket.
- The run's in-memory summaries (code entry point, test rows) are not rewound; the deployment check rebuilds what P7
  shows.
