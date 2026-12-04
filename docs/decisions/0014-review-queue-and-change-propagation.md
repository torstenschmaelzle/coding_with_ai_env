# 0014 — Review one artefact at a time; changes propagate through the trace graph

- **Status:** Accepted
- **Amended by:** [ADR 0016](0016-change-sets.md) (change sets: transitive impact, requirement tickets)
- **Date:** 2026-11-19
- **Deciders:** Torsten, Valeria (to confirm)
- **Discussion:** [2026-11-19 first local run](../discussions/2026-11-19-first-local-run.md)
- **Affects criteria:** C2, C3, C5; P1–P7; ENV-02, ENV-12, ENV-63
- **Builds on:** [ADR 0006](0006-design-model-as-source-of-truth.md) (one model, stable IDs),
  [ADR 0013](0013-agent-output-contract.md) (revisions are deltas), [plan §2.3](../implementation-plan.md)
  (`compute_impact`, `plan_change`, `dispatch`)

## Context

Valeria's first local run (P1 → P6) showed two connected problems.

1. **Review is all-or-nothing.** Each phase ends in one gate: approve or revise *everything*. The
   developer cannot approve requirement 3 and ask for a change to requirement 5, cannot approve the use
   case diagram before the classes, cannot review one code file at a time. Questions arrive as one long
   form. That is hard to read (C3), and it hides what the developer actually checked.
2. **A change has no defined consequences.** If the developer changes one requirement, the domain model
   or one file, today the only option is to regenerate the whole phase. Nothing says which other
   artefacts are now out of date, conflicting requirements are not noticed, and an already approved
   later phase is silently stale. This is exactly what C2 grades ("alignment of artefacts under change").

What we already have makes a precise answer possible: every artefact element is in one model with a
stable ID; elements reference each other by ID (a class realises a domain concept, a sequence message
calls an operation, a test verifies an acceptance criterion); trace links connect the layers; code carries
`# trace:` comments; every element has a status `draft | approved | suspect`. Only the mechanism that
*uses* this is missing.

## Options considered

1. **Regenerate downstream on every change.** Simple. But every change re-asks the LLM for everything
   after it: slow, costly, and IDs/approvals churn, which breaks C2 and C5. Rejected.
2. **Restart the phase (or the whole process) when something changes.** What we do now. Safe but makes
   the developer re-review work that did not change; useless in P7 maintenance. Rejected.
3. **Review queue per phase + impact analysis over the model + targeted delta repair.** Each artefact is
   a review item with its own approval. A change marks exactly the dependent items `suspect`; each
   suspect item is re-checked by its agent as a delta (ADR 0013) and comes back for review with "why".
   Conflicts within a layer are found by checks, not by regeneration.

## Decision

Option 3. One mechanism serves P1–P6 review, P3 refinement and P7 change requests.

### 1. Review items and the review queue

- A **review item** is the unit the developer approves: one clarifying question (answer), one
  requirement, one diagram (P2), one file (P4), one test module (P5), the deployment (P6).
- Each phase has an ordered **review queue**. The developer sees one item at a time (with a list of all
  items and their status beside it) and can **approve**, **edit directly** (requirement fields, PlantUML
  source, code), or **ask for a change** with a prompt. The phase gate closes when every item is approved.
- P1 questions: one per screen, answer or "use the assumption", then the next.
- P2 order (follows the dependencies, so each diagram is reviewed after what it is built from), grouped:
  1. **Scenarios** — use case diagram
  2. **Structure** — domain model → design class diagram (+ state machine where a class has a status
     enum, Lakeside L4)
  3. **Behaviour** — one sequence diagram per use case
  4. **Architecture** — component diagram → deployment diagram

  The assignment requires use case, class, sequence/activity, component/deployment. Domain model and
  state machines are extra; whether to keep them is Q22.
- P4 order: enums and entities → services → entry point, then `requirements.txt`. Code is shown with
  syntax highlighting (Pygments, server-side, no JavaScript build).

### 2. Impact analysis (deterministic, `consistency/impact.py`)

The model is a dependency graph. An edge *A depends on B* exists when A references B's ID in a field
(e.g. `realises_concept`, `op_ref`, `verifies`, `use_case_id`) or when a trace link goes from A to B
(`realises`, `refines`, `verifies`, `deploys`). Code symbols depend on the IDs in their `# trace:`
comments; a file depends on all of them; a test function on its `TST-` element.

`compute_impact(model, changed_ids) -> ImpactSet` walks these edges **downstream** (towards code and
tests) and returns the affected review items per layer, plus the elements that were not touched (for
the impact preview: "1 REQ, 1 use case, 3 classes, 2 files, 3 tests affected; 37 unchanged").

### 3. What happens on a change

```mermaid
flowchart LR
    E[Developer edits item X<br/>or asks for a change] --> P[ModelPatch on X<br/>diff shown, applied]
    P --> C[Same-layer checks<br/>conflicts with siblings]
    P --> I[compute_impact X<br/>downstream items]
    I --> S[approved dependents → suspect<br/>'because X changed']
    S --> R[agent re-checks each suspect item<br/>as a delta: change or 'still fits']
    R --> Q[back in the review queue<br/>developer approves]
```

- **Not yet approved dependents** (the normal first pass): nothing to repair — they are generated later
  from the changed item anyway.
- **Approved dependents:** become `suspect` with the reason. Their agent gets the change (before/after of
  X) and the current element with its IDs and answers with a delta (ADR 0013) or "no change needed".
  "No change" items are listed together and confirmed with one click; changed items get a diff.
- **Phases already passed:** a change in P2 while the run is in P4 re-opens only the suspect items of P2
  and later phases, not the whole phases. The run goes back to the earliest phase with a suspect item and
  forward again; untouched approvals stay. This is the same path a P7 change request takes.
- **Code edited by hand:** drift detection (ENV-63) turns the edit into findings; the developer chooses
  per finding "update the design" (deterministic patch from the code, then the same propagation) or
  "revert the code". A change of a method *body* stays in the code layer; a change of a *signature* is a
  design change.

### 4. Conflicts within a layer (e.g. two requirements)

Changing one requirement does **not** restart P1. After the edit:

- deterministic checks: dangling references, duplicate names, a requirement without acceptance criteria;
- one RequirementsAgent `check` call: "does the changed requirement contradict or duplicate another?"
  returns pairs with a reason (Lakeside L3 is the design-level version of the same check).

A conflict is shown on both requirement cards. The developer resolves it: edit one of them, ask the agent
to reconcile *only that pair* (a delta on two items), or accept it with a note. The phase gate stays
closed while a conflict is open. The same pattern holds in P2: the consistency rules (Lakeside L1–L5,
coverage) run after every diagram change, and their findings are review items of their own.

### 5. Editing PlantUML source

The developer may edit the source of a diagram. Use case and class diagrams are parsed into a
`ModelPatch` (the parser in the W2 plan). For the other diagrams the edited source and the current view
go to the DesignAgent as a delta request ("make the model match this source"). Either way the result is a
normal patch with a diff, followed by the same propagation.

## Consequences

- C2 becomes demonstrable step by step: "you changed the domain concept Booking → 1 class, 2 sequence
  messages and 3 tests are suspect; 2 were re-checked unchanged, 1 was updated."
- More, smaller LLM calls (one per suspect item) instead of whole-phase regeneration: cheaper per change,
  and they cache well in replay mode.
- The graph (`graph.py`) changes shape: phase gates become a loop over review items, plus a `propagate`
  step. This is the largest change; it replaces the plain `revise` loop per phase. Torsten's ADR 0013
  delta builders are a prerequisite for the re-check step.
- The UI needs: a question wizard, requirement cards, a review list per phase, a PlantUML/code editor
  (textarea first), syntax highlighting, an impact preview, suspect badges.
- Order of work (stage 1 is useful on its own, stage 3 can be cut):
  1. **Review items in the UI** — one question at a time, requirement cards with approve / edit / ask
     per requirement, P2 queue in the order above, P4 one file at a time with highlighting, P6 "start
     the app" with its link. Changes still re-run the current phase for now.
  2. **Propagation** — `compute_impact`, `suspect` marking, delta re-check per item, conflict check for
     requirements, going back to the earliest suspect phase.
  3. **Source editing** — class/use-case PlantUML parser, LLM translation for the other diagrams.
- Wrong if: the dependency graph misses real dependencies (a change breaks something that was never
  marked suspect). We would notice in the C2 demo or in tests failing after a change; the fix is more
  explicit references in the builders, not a different mechanism.
