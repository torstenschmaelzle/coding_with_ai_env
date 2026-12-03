# 0027 — The agent reconciles a requirement conflict first; the developer reviews the result

- **Status:** Proposed
- **Amends:** [ADR 0014](0014-review-queue-and-change-propagation.md) (P1 conflicts block until the developer decides)
- **Date:** 2026-12-03
- **Deciders:** Torsten, Valeria (to confirm)
- **Discussion:** live run 2026-12-03, ticket CR-004 (monthly budget) on the expense tracker
- **Affects criteria:** C1, C4; ENV-12, ENV-13, NFR-06

## Context

After a change made by the agent (a ticket's change set, "ask the agent for a change", a change request from a
later gate), the conflict check marks requirements that contradict or duplicate another one. Until now each
conflict blocked approval and waited for the developer to click "Let the agent reconcile" — a click whose answer
was obvious in most cases. In the CR-004 run six requirements were blocked at once, and a reconcile the developer
asked for added a sentence that created a new duplicate.

## Decision

1. When a conflict is found after an **agent's** change, the agent reconciles it right away: one `revise` call per
   conflicting requirement with the conflicts as the instruction, then one re-check. **Once, never a loop.**
2. The developer sees the result on the requirement card: which conflict, **before → after**, and *Undo*, which
   writes the old text back (with its own AC- IDs) and restores the conflict for the developer to decide.
3. What the re-check still finds:
   - a **contradiction** stays blocking, as before;
   - a **duplicate** is only a note ("still overlaps …"), not a block — a repeated sentence cannot make tests fail.
4. A contradiction the agent reconciled is never approved in bulk: "Approve all" skips it; it needs its own approval
   (the agent picked a side). "Keep both" counts as the developer's decision and lifts this.
5. The developer's **own edit** is never rewritten: a conflict after a manual edit is shown as before.
6. The reconcile instruction forbids the fix that caused the CR-004 loop: no added references to other requirements;
   a duplicated behaviour is stated in one requirement only.

## Consequences

- One click less per conflict; the developer still approves every changed requirement (gates unchanged).
- One extra `revise` and one `check` call per conflicting requirement (cached like any call).
- If the reconcile call fails or its patch is invalid, the conflict stays with the developer, as before.
- Design conflicts in P2 keep their own flow (ADR 0016 §5); the same pattern could be applied there later.

## Tests

`tests/orchestrator/test_p1_reconcile.py`: reconciled without asking; one attempt only; duplicate left is a note;
a reconciled contradiction needs its own approval; undo restores text, IDs and the conflict; a manual edit is never
rewritten; the card shows before → after and Undo.
