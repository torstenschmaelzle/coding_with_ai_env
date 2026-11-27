# 0016 — Change sets: assess a change, mark its full impact, review only what it touched

- **Status:** Proposed
- **Date:** 2026-11-20
- **Deciders:** Torsten, Valeria (to confirm)
- **Discussion:** [2026-11-20 Number Guess run](../discussions/2026-11-20-number-guess-run.md)
- **Affects criteria:** C2, C3, C5; P1, P2, P7; ENV-60, ENV-61, ENV-62, ENV-12
- **Amends:** [ADR 0014](0014-review-queue-and-change-propagation.md) §2–3 (one-step marking),
  [ADR 0015](0015-working-deployment-tickets-and-reproduce-first.md) §2 (requirement tickets)

## Context

Valeria's Number Guess run (single player, deployed) tested a real requirement change: a P7 ticket "make it
multiplayer …" with no target. Nothing happened: tickets without a target were refused, and with a target the
path changes ONE element. A real requirement change modifies several requirements (REQ-013 "single-player
CLI") and adds new ones (turns, per-player numbers, the win/tie rule, play again). ADR 0014 marks only the
*direct* dependents of a change and lets re-checks continue the chain, so there is no full impact summary,
nothing is recorded on the ticket, and nobody decides whether the change is fundamental.

In an earlier run she asked the use case diagram for "multiplayer": two use cases appeared, while REQ-013,
the domain model, the classes and the code stayed single-player. Nothing checked the diagram change against
the approved requirements.

## Decision

A requirement change — from a ticket, or from a diagram change that turns out to be one — is a **change set**.

1. **Assess.** The RequirementsAgent reads the change and the whole model and proposes the change set: which
   requirements are modified (keeping their IDs and kept criteria), which are added, which are removed, the
   questions it cannot answer itself (asked one at a time, one round), and whether the change is
   **fundamental** (it changes what the system *is*, e.g. single → multiplayer) with the reason. The ticket
   needs no target. The developer reviews the change set in P1 like any requirement.
2. **Impact, transitive.** When P1 is approved, the impact of the changed, new and removed requirements is
   computed over the whole trace graph (`impact_closure`: downstream, until nothing new is reached): use
   cases, domain, classes, state machines, sequences, components, deployment, code files, tests. It is
   recorded on the ticket (`seeds`, `impact`, `impact_summary`: "N elements, M files, K tests affected; X
   untouched") and logged as an `impact` event.
3. **Scope.** Fundamental: P2 rebuilds every affected view in order (use cases → domain → classes → sequences
   → states → deployment) from the changed requirements, as a delta (`DesignAgent.revise` + `reconcile`), so
   every element that survives keeps its ID; each rebuilt view's changes mark the views after it. Not
   fundamental: each suspect diagram is re-checked as in ADR 0014.
4. **Marks.** Every artefact the ticket touches is marked on the ticket (`marks`: ID or file → `new`,
   `changed`, `removed`, `suspect`) and, for model elements, by its status (`draft` / `suspect`). The review
   lists of P1, P2, P4 and P5 show a badge (`CR-002 · changed`) and list only marked items while a ticket is
   being worked on; the rest is collapsed under "N unchanged". Code and tests regenerate only marked files;
   P6 checks again. The ticket closes when everything it marked is approved and the deployment runs.
5. **Diagram changes are assessed.** After every change to a diagram, one check asks whether it contradicts or
   goes beyond an approved requirement. If so the diagram is in **conflict** and cannot be approved until the
   developer chooses: (a) *turn it into a requirement change* — a requirement ticket, assessed as in 1; (b)
   *revert* the diagram to what it was before the change; (c) *keep* it with a note; or asks for a narrower
   change. Propagation inside P2 is transitive too.

This replaces ADR 0014's one-step marking: `_propagate` marks the closure. Re-checks stay: they decide what
actually changes; the closure decides what must be looked at.

## Consequences

- C2: the demo shows a requirement change end to end with its impact summary, and why it was handled as a
  redesign; a diagram change that contradicts a requirement is caught where it happens.
- A fundamental change re-runs the DesignAgent for the affected views (more LLM calls), but never rebuilds what
  the closure did not reach, and IDs survive (traces, code, tests stay connected).
- New: `requirements.assess` and `design.check` prompts, `ChangeRequest.marks / fundamental /
  impact_summary`, `impact_closure`, the ticket question round, the conflict actions on diagrams, the badges.
- Wrong if the closure is too wide to be useful (every change touches everything). We would see it in the
  impact summaries; then the closure stops at elements the re-check reports unchanged, as ADR 0014 did.
