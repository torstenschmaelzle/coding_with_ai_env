# 0020 — P3 design critique: findings the developer ticks become a design change set

- **Status:** Proposed
- **Date:** 2026-12-01
- **Deciders:** Torsten, Valeria (to confirm)
- **Discussion:** [2026-12-01 W4 plan](../discussions/2026-12-01-w4-plan.md)
- **Affects criteria:** P3, C1, C2, C4; ENV-22, ENV-23; builds on [ADR 0017](0017-design-change-sets-and-consistency-pass.md),
  [ADR 0018](0018-env-tools-and-tool-loop.md), [ADR 0019](0019-agents-use-env-tools-over-mcp.md)

## Context

The brief asks P3 (design refinement) for a self-review: "missing classes, unclear responsibilities, uncovered
requirements", and for comments that change all diagrams consistently. ENV-23: "A design review checks the diagram
set against the consistency rules … and requirement coverage, and proposes fixes." Our plan had a DesignCritic in W2;
it was never built. P3 existed only as a label: `commit_p2` went straight to code. The consistency pass of ADR 0017
catches what rules can see (an operation without a sequence, a class outside every component), not judgement
questions (a class that does too much, a rule attached to the wrong message, a missing repository).

## Options considered

1. **Critic findings shown as text only** — cheap, but the developer has to turn each into a change request by hand.
2. **A reviewer that edits the design itself** — fast, but changes reach the design without the developer choosing
   them, and a second editing path would bypass the change-set machinery of ADR 0017.
3. **Findings the developer ticks, applied through the existing design change set** — one editing path for every
   design change (developer, ticket, critique), IDs survive, every applied finding is recorded as a ticket.

## Decision

Option 3.

- **New agent `DesignCritic`** (`agents/critic.py`, prompt `design.critique`, registry entry with tools
  `read_view`, `read_element`, `search_model`, `query_trace`, `run_checks`, `what_if` over MCP). It reads the approved
  requirements, every view as PlantUML with IDs, and the open rule findings, and returns at most 8 findings:
  `kind` ∈ missing_element · unclear_responsibility · uncovered_requirement · inconsistency · naming, the `view` where
  the fix is made, the element and requirement IDs, `why` and a concrete `suggestion`. It only proposes.
- **Code checks every finding:** unknown IDs dropped and reported (aliases such as `NOD_002` copied from the PlantUML
  are mapped back to `NOD-002`; acceptance criteria count as requirement references), unknown views emptied,
  duplicates and empty findings removed, at most 8 kept.
- **Graph:** `commit_p2 → critique → P3 gate`. The critique lists the rule findings first (no LLM), then the critic's.
  At the gate the developer ticks findings and **applies** them (optional comment), **approves** the design, or
  rejects. Applying works like a developer's diagram change in P2 (ADR 0017): the view(s) the ticked findings name
  are revised first, as deltas (IDs survive); then `_design_change_set` brings every other view in line, runs the
  consistency pass and the requirements check. Findings without a view go to the change set over the whole design.
  The change is recorded as one design ticket with marks; P2 reviews the changed diagrams; after their approval the
  ticket is closed ("applied in P3") and the critic runs again (round 2, …). If nothing changed, the ticket is closed
  as rejected and P3 says so. Approving P3 sets `p3_done` and goes to P4.
- **When the critique does not run:** after P3 was approved (later design changes from tickets or change requests
  keep ADR 0017's consistency pass), and for tickets that did not come from P3. Runs without `P3` in their phases
  go from P2 straight to P4 as before.
- **A ticket of the first design is closed with P2** (2026-12-05): a change set made while the design is still
  being built (a P2 finding fixed, a diagram changed) is closed when P2 is approved. Left open, P3 took it for a
  later change and skipped the critique (room booking, Jass-Tisch). The phase bar shows P3 "skipped" when a run
  went past it without an approved critique.
- **The P3 ticket is closed before P4:** an open ticket would make P4 review only marked files; the first code
  generation must see the whole design.
- **Replay:** a step that gets tools after its call was recorded without them replays the recorded call in
  `replay-strict` instead of missing (found when a recorded headless run was replayed).
- UI: P3 panel with one card per finding (checkbox, kind, view, rule/critic, why, suggestion, clickable IDs), comment
  box, apply / approve / reject; the phase bar shows P3. Headless runs approve P3 unless the script says otherwise.

## Consequences

- P3 is a real phase with its own agent, gate and loop; the brief's P3 self-review and ENV-23 are met, and ENV-22's
  "all affected diagrams consistently" holds for critique changes because they use the same change set.
- Measured live (1 Dec): on the room-booking design the critic used 3 rounds and 9 tool calls (over MCP), 16k tokens,
  and returned 8 findings, among them a real modelling error no rule caught (the duration check annotated with the
  cancellation rule BR-001), a missing availability check for "book a *free* room", a missing repository, and a
  cancellation that bypasses BookingService. Three ID problems in that run led to the alias and criteria handling.
- Cost: one critic call per round (with tool rounds), plus the change set when findings are applied.
- Every applied finding leaves a closed design ticket with its impact summary: the history shows what P3 changed.
- Found in the first live P1→P3 run (1 Dec): (a) the first version sent the findings to the change set as "no view
  changed yet" — but the change set asks which OTHER views must follow a change, so it only proposed sequences that
  call a class nobody had added; now the named view is revised first. (b) A sequence revision failed because the
  model named its alt blocks `ALT-001`, which the validator took for a reference to a missing element — this broke
  every live design change touching sequences with alt blocks, not only P3; alt-group labels shaped like IDs are now
  written `alt_001` (regression test in `test_design_agent.py`).
- Second live P1→P3 run (small task CLI, after both fixes): round 1, 8 findings (3 tool rounds); F1 applied → classes
  revised (8 elements), the change set revised the sequences (18 elements), ticket CR-001 recorded and closed; round 2,
  8 new findings (4 tool rounds); approved. The critic cost about 48k tokens per round on this design (P2: 182k).
  Round 2 also reported near-duplicate sequences that the sequence revision had added instead of updating — a weakness
  of the sequence revision (failure log, open), found by the critic.
- We would revisit option 2 if developers always apply every finding (then the tick is friction), or split the
  critic per view if one call misses view-specific problems on large designs.
