# 0033 — Lean pipeline: one call per design step, findings inform, every loop ends after one attempt

- **Status:** Superseded by ADR 0035
- **Date:** 2026-12-05
- **Deciders:** Torsten, Valeria (to confirm)
- **Affects criteria:** C1, C2, C3, C6; ENV-20, ENV-22, ENV-23, NFR-06
- **Revises:** ADR 0014 (view-by-view review), ADR 0016 §5 (LLM conflict check after a change), ADR 0017 (design
  change set cascade), ADR 0020 (verifying P3 rounds), ADR 0026 (four repair rounds)

## Context

The room booking run on 5 Dec (DeepSeek V4 Pro) spent 2.6 M tokens and about $6 without leaving P2:

| Step | Calls | Tokens |
|---|---|---|
| Sequence diagrams (one call per use case, 11 per pass, 5 passes) | 5 | 970 k |
| Class diagram revisions | 7 | 840 k |
| Design change sets (tool loop up to 8 rounds) | 4 | 470 k |
| P3 critique (tool loop) | 1 | 180 k |
| Everything generated the first time (use cases, domain, states, components, P1) | | ~100 k |

85 % went into repair, not into the design. Four loops were stacked (the agent's tool loop, the change set
cascade, the consistency pass after each change, the auto-fix on approve) and none knew about the others. Every
rule finding blocked, so a wrong finding stopped the run: rule L6 read "Booking" in the label "ValidationException:
Booking duration …" as a return type, the DesignAgent was sent three times to fix a correct diagram, and could not,
because it may only change the design and had no way to say "the check is wrong". A requirement conflict about
one sequence was attached to all eleven and blocked them all.

## Decision

Lean mode is the default (`ENV_LEAN=0` brings back the view-by-view flow):

1. **The first design is one call** (`design.all`): every view at once, cross-view references by the answer's own
   keys, turned into IDs view by view by code. **One sequence diagram, for the main flow.** One P2 review.
2. **A change to the design is one call** over the whole design (a developer's change, applied P3 findings, a fix):
   the answer is the complete design, reconciled so everything that keeps its name keeps its ID. No cascade over
   the other views and no extra LLM conflict check; the consistency pass runs as code afterwards.
3. **Findings inform, they do not block** P2. On approve, open findings get **one** attempt per finding set, in
   one call, and the DesignAgent says for each **whose fault** it is:
   - *design* — it fixes it;
   - *requirement* — it may not edit requirements: a **requirement ticket** is opened with its reason, for the
     developer to decide;
   - *check* — the finding is recorded as an accepted deviation "disputed by the DesignAgent" with its reason,
     visible in the review.
   What is left after that attempt is logged as a note and the design is approved.
4. **Refinement is two calls:** the critic reviews once (no tool loop), the developer ticks findings, one call
   applies them all; the applied change is reviewed in P2 and P3 ends — no second LLM review round.
5. **P5/P6 repair: two automatic rounds**, then the developer decides.
6. **A hard budget per run:** `ENV_RUN_BUDGET_USD`; once spent, the run stops at the error gate.
7. "Every use case has a sequence" (COV-UC) and "every class appears in a sequence" (COV-SEQ) are not reported in
   lean mode: one main sequence is the design, not a gap.

## Consequences

- A first design is one call instead of about twenty; a change is one call instead of a change set of three to
  fifteen; no loop can repeat itself.
- The developer sees more notes and fewer stops; a wrong check costs one call, not a stopped run.
- Less detail: one sequence diagram instead of one per use case. The class diagram and the requirements still
  drive code and tests.
- The per-view flow stays available (`ENV_LEAN=0`) and keeps its tests.

## Addendum — what the first lean runs showed (5 Dec, evening)

Three showcases (task CLI, room booking, Kaffeekasse) were run end to end on DeepSeek Flash, the logs read after
each run, and the causes fixed in the environment — never by editing a generated app:

| Run finding | Cause | Fix |
|---|---|---|
| $5.40 for three runs whose token count priced at $0.33 | `provider.sort = throughput` sent Flash to hosts charging up to $2.42 per M output tokens (listed: $0.20) | DeepSeek calls ask for the fastest host **under a price cap** (`ENV_OR_MAX_OUT`, default $0.30/M) that is fast right now (`preferred_min_throughput`) |
| One CodeAgent answer: 131 072 tokens, 20 minutes | the model reasoned in a loop until the provider's maximum | `max_tokens` 32 000 (`ENV_LLM_MAX_OUT`); a cut-off answer takes the normal repair path |
| Tests replaced `datetime` by a stand-in class; two repair rounds changed correct code in opposite directions | each test guessed which module reads the clock | every app has `app/clock.py`; code reads the time only through `clock.now()` (rewritten deterministically after every code change), tests set it with one `monkeypatch.setattr(clock, "now", …)` |
| A form field was sent as a query parameter: 422 | the route list showed `amount: float`, not `= Form(...)` | the route list says how each parameter is sent (`[form field: data=]`, `[query: params=]`, `[JSON body: json=]`) |
| The FailureAnalyst ran 8 tool rounds (115 k tokens) and could not see the failing test | it got the pytest output, cut to 3 000 characters | it gets the source of the failing tests; with the whole project in the prompt it answers in one call |
| A design change was lost: "MSG-001 refers to PAR-001, which does not exist" | the one-call design was validated after each view | the views are applied, then the design is validated once as a whole; a failed change gets one retry with the errors |
| A TWINT payment change regenerated ten unrelated classes | the one-call design rewords every description; each reworded element counted as changed | only substantive changes (structure, signatures, rules, links) are reviewed again and reach the code |
| `TaskNotFound` was a plain class; every `raise` failed | only names ending in Error/Exception became exceptions | also NotFound/Denied/Exceeded/Conflict/Failed and classes the design describes as raised; the design prompt names exceptions "...Error" |
| Tests called `python -m app`; the entry point is `app/main.py` | — | every app has `app/__main__.py` |
