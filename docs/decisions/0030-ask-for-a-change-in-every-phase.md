# 0030 — Ask for a change in every phase; the system decides where it starts

- **Status:** Proposed
- **Amends:** [ADR 0014](0014-review-queue-and-change-propagation.md) (a change request needs a chosen target), [ADR 0016](0016-change-sets.md) (change sets only from P7 tickets)
- **Date:** 2026-12-05
- **Deciders:** Torsten, Valeria (to confirm)
- **Affects criteria:** C2, C3; ENV-12, ENV-60, ENV-61, ENV-62

## Context

A developer who notices in P3 or P5 that something is missing had to know what kind of change it is: a requirement,
a diagram or a file, chosen from a list — and a new requirement could only be added in P1 or as a P7 ticket. The
developer wants to say what they need and have the environment work out the rest.

## Decision

1. Every gate (P1–P6) has **Ask for a change**: free text, the target optional ("Let the system decide"). P7
   tickets get the same choice for their kind.
2. The **ChangeAnalyst** (new, Sonnet with high effort under the tiered profile; read-only tools over the whole
   model and code) decides only where the change **starts**: `requirements`, `design` (one diagram or the whole
   design), `code` (one file) or `bug` (deployed app). When unsure it picks the earlier level.
3. What the change affects is **not** decided by an LLM: the impact analysis follows the trace links from the
   starting point (`consistency.impact`), as for every change since ADR 0014.
4. The existing paths make the change; every change becomes a ticket (recorded, closed with the deployment that
   contains it, undoable):
   - requirements → the RequirementsAgent's change set (new, changed, removed requirements) → review in P1;
   - one diagram → the change request on it → P2; the whole design → the design change set (ADR 0017) → P2;
   - code → the CodeAgent changes the file → review in P4;
   - bug → reproduced by a failing test first (ADR 0015).
   From there the run goes forward through every later phase, redoing only what is marked.

## Consequences

- One more LLM call per change; the developer no longer has to classify the change.
- Before deployment a "bug" is treated as a code change; without code a code change starts at the design.

## Tests

`tests/orchestrator/test_ask_for_change.py`: a new requirement from P1, P3 and P4 becomes a change set reviewed in P1;
a change to one diagram goes to P2; a code change goes to P4 with its file marked; a P7 ticket without a kind is
classified; the UI offers it with "Let the system decide".
