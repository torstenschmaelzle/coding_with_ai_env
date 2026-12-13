# 0017 — A design change keeps the whole design consistent; the consistency pass reviews every view

- **Status:** Accepted
- **Date:** 2026-11-20
- **Deciders:** Torsten, Valeria (to confirm)
- **Discussion:** [2026-11-20 Number Guess run](../discussions/2026-11-20-number-guess-run.md) (section "Design changes")
- **Affects criteria:** C2, C7; P2, P3, P7; ENV-22, ENV-24, ENV-62
- **Builds on:** [ADR 0016](0016-change-sets.md) (change sets for requirements, marks, review only marked)

## Context

After ADR 0016 a requirement change keeps everything aligned, but a **design** change does not: propagation only
follows "depends on" edges downstream, so the views before the changed one (use cases, domain) are never
revisited; an ADDED element has no dependents and reaches nothing (a class only the class diagram knows); a
REMOVED element only gets its references cleaned up, nobody asks whether a sequence now needs another call.
And the Lakeside consistency pass (project brief §6, L1–L5) the assignment names as P3's self-review does not
exist.

## Decision

1. **Design change set.** After a diagram change has been applied and passed the requirements check (ADR 0016
   §5), the deterministic consistency pass (3) lists the concrete gaps; then the DesignAgent assesses the change
   against **all** other views, upstream and downstream ("for this change to be consistent, which other views
   must change and how?"), given the change (added / changed / removed elements), every view's PlantUML and the
   gaps. Each view that must change is revised as a delta (`revise` + `reconcile`, IDs kept), in dependency
   order. The requirements check runs once more over the whole change set; a conflict is handled as before.
   Requirements are never edited from a design change (they stay upstream, via the conflict).
2. **Recorded and marked like a requirement change.** A design change that reaches other views becomes a
   design ticket (`ChangeRequest`, kind `design`, source developer), with marks, history and an impact summary
   ("N element(s) in M view(s) changed; X untouched"). Changed views carry the badge and are reviewed alone, in
   dependency order; "revert" undoes the whole change set; the downstream closure marks code files and test
   modules, which regenerate only where marked; the deployment that contains the change closes the ticket.
3. **Consistency pass** (`consistency/rules.py`, deterministic), over the views generated so far:
   - **L1** a business rule used as a state-transition guard is also enforced by an operation or a sequence
     message; **L2** every class in a sequence is in a component, every component is deployed on a node;
     **L4** a state machine's states are its status enum's literals; **L5** every use-case actor appears in a
     sequence; **L6** (added 2026-12-03) a sequence's return arrow that names a model type names the type the
     called operation declares (an error type on it is a raise); **L3** (no diagram contradicts a constraint)
     stays the LLM requirements check.
   - **Coverage:** every class with operations is used in ≥ 1 sequence (data-only classes — stereotype entity
     / dto — and classes marked `technical` are exempt); every class is in a component; every use case has a
     sequence; every functional requirement is traced to ≥ 1 design element.
   - It runs after every design change and at every P2 gate. A finding shows on its diagram and blocks approving
     it until it is fixed or the developer accepts it with a note — stored as an `AcceptedDeviation` (DEV-…) in
     the model, so it is visible and versioned. This is P3's self-review.
4. **P7 design tickets without a target** are worked as a design change set over the whole design (1), not
   refused and not sent to the RequirementsAgent.

## Consequences

- C2 has its design-change demo: "split GameService into GameService and TurnLoop" updates the sequences, the
  component and checks the domain, marks the code and tests — all reviewed one by one; "add a Scoreboard" is
  caught as going beyond the requirements and becomes a requirement change.
- Each design change costs one more LLM call (the assessment) plus one per view that must change.
- A busy P2 session creates several design tickets; they are history, closed by the next deployment.
- Wrong if the assessment over-reaches (changes views that did not need it); the review of marked items shows it,
  and "revert" undoes the whole set.

## Implementation notes

- **Where it runs:** after a diagram change in P2 (`design_apply`) and after one sent back from a later gate
  (`change_request`); after a ticket's rebuild and re-checks the consistency pass repairs what is left.
- **The assessment replaces the one-step suspects within the design:** once every view was assessed, other
  diagrams are not marked suspect again; the closure still reaches code files and test modules. A test module or
  entry-point file that names a changed class is marked as well (tests trace to requirements, glue to the
  component, so the graph alone does not reach them).
- **Only touched diagrams go back to draft:** a change to one sequence leaves the other sequences approved.
- **Revert** restores the model, the ticket it opened and the suspect marks from before the change
  (`.env-run/before/`). It is offered on the changed diagram while it is not approved.
- **Beyond → requirement change → design:** the diagram that went beyond keeps its change; once the new
  requirement is approved, that view is traced to it and its change set runs (`design_origin`).
