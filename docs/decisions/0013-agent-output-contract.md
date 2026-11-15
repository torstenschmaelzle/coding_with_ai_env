# 0013 — Agent output contract: domain-shaped drafts, code builds the patch, revisions are deltas

- **Status:** Proposed
- **Date:** 2026-11-15
- **Deciders:** Torsten, Valeria (to confirm)
- **Discussion:** [2026-11-15 W1 review](../discussions/2026-11-15-w1-review.md)
- **Affects criteria:** C2, C4, C7; ENV-06, ENV-22, NFR-06
- **Refines:** [implementation plan §1](../implementation-plan.md) ("every LLM agent returns a `ModelPatch`") and [ADR 0008](0008-agent-roster-and-orchestration.md)

## Context

Plan §1 says agents return a `ModelPatch` (flat ops with `$handles`). The grader expected 20–40 % of
first-try design patches from a flash model to fail on exactly that syntax. While building P1, the
RequirementsAgent took a different route that worked better: the LLM answers in a **domain-shaped JSON**
(requirements with their own keys, `based_on_questions` indices), and deterministic code (`to_patch`)
turns it into the `ModelPatch`. References the LLM gets wrong are dropped and shown as warnings instead
of corrupting the model. W2 starts the DesignAgent (8 views, cross-view references), where this matters
far more, and a second question appears: when the developer revises an **approved** design, regenerating
it would allocate new IDs and break every trace link, sequence reference and test that points at it.

## Options considered

1. **LLM writes `ModelPatch` ops directly** (plan §1). One generic format; but the model must manage
   handles, collections and nested parents, which is the failure mode the grader predicted.
2. **Domain-shaped draft per view + deterministic builder per view** (what P1 does), regenerating the
   whole view on every revision. Robust first drafts; but revisions churn IDs (C2, C5 break).
3. **Option 2, plus revisions as deltas:** the revise prompt shows the current view *with its IDs*;
   the draft schema lets each item either reference an existing ID (`"ref": "CLS-003"`) or use a local
   key for new items; the builder emits `update`/`rename`/`add`/`remove` ops against existing IDs.

## Decision

Option 3, as the contract for every agent that changes the model:

- **Output:** one Pydantic *draft schema per agent and view* (e.g. `ClassDiagramDraft`,
  `SequenceDraft`), named in the domain's terms, never containing patch syntax or `$handles`.
- **Builder:** a pure function `draft → (ModelPatch, warnings)` per draft schema, unit-tested without
  an LLM. All ID allocation, cross-view linking and trace links happen here.
- **Validation before the gate:** builder output is previewed; validation errors go back to the agent
  once with the exact problems, then to an error gate (implemented for P1 on `feat/w1-hardening`).
- **Revisions:** the agent sees the current elements with their IDs and returns only what changes.
  Existing IDs are never re-created; a removed item becomes an explicit `remove` op that the diff dialog
  shows. First drafts and revisions use the same schema (`ref` is optional).
- **Granularity:** one view per DesignAgent call, in the order domain → design classes → use cases →
  sequences → states → components/deployment (plan §9 improvement 5). Spike B numbers can widen this.

## Consequences

- The `ModelPatch` stays the single internal change format (store, diff dialog, undo, log); only the
  LLM-facing format changes. No change to ADR 0006 or the store.
- ~1 builder (≈ 60–120 lines + tests) per view: more code than option 1, but deterministic and testable,
  and it is where the cross-view consistency of P3 is enforced.
- Stable IDs through revisions make C2 demonstrable ("this rename touched 1 element; 4 traces kept").
- The RequirementsAgent's revise path must move to deltas too (today it regenerates the unapproved
  draft, which is fine before the first approval, not after).
- Re-evaluate after Spike B: if first-try validity of drafts is high, views may be merged per call.
