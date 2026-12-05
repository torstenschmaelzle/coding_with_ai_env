# 0022 — Test strength per requirement: faults seeded automatically into the code a requirement traces to

- **Status:** Proposed
- **Date:** 2026-12-01
- **Deciders:** Torsten, Valeria (to confirm)
- **Discussion:** [2026-12-01 W4 plan](../discussions/2026-12-01-w4-plan.md)
- **Affects criteria:** C7, C1; ENV-43, ENV-44; replaces the "demo mutants" of the implementation plan §2.4 (W3)

## Context

P5 shows which tests pass, not whether they would catch a bug: the Number Guess run had green tests on a broken
program. The plan had curated demo mutants in `04-tests/demo-mutants.json` (written by hand per showcase) and one
`mutmut` run for the report. Neither was built, curating per showcase does not scale to a project generated live,
and a mutation score over the whole program says nothing about one requirement.

## Options considered

1. **Curated mutants per showcase** (the plan) — a convincing demo, but hand work per project and nothing for a new one.
2. **`mutmut` over the whole code** — a standard score, but slow (every mutant runs every test), a new dependency,
   and not per requirement.
3. **Faults seeded automatically along the trace links** — for each requirement whose tests pass, take the
   functions of the operations that realise it (or carry a rule derived from it, `# trace: OP-…` in the code), apply
   a few classic mutation operators on the AST, and run only that requirement's test module against each fault in a
   copy of the project.

## Decision

Option 3, in `env/testing/mutants.py`, no LLM.

- Operators: each operator of a comparison flipped (`<`↔`<=`, `==`↔`!=`, `in`↔`not in`, `is`↔`is not`; a chained
  `0 < h <= 2` gives one fault per operator, so a boundary is one), `and`↔`or`, `not` removed, integer +1,
  `True`↔`False`. At most 4 per requirement (`--seeded-faults`), spread round robin over its functions, comparisons
  first.
- Runs after every P5 test run, only for requirements that pass (a red requirement needs no proof); 4 pytest
  processes in parallel, 30 s per fault (a fault that hangs counts as caught).
- The P5 card shows "n of m seeded faults caught" per requirement and lists the survivors (file, line, operation,
  before → after); the activity feed gives the total.
- On in `env serve` / `env run` (default 4); `RunManager` defaults to 0, so the environment's own tests stay fast.

## Consequences

- A surviving fault is a concrete gap ("`>= 18` → `> 18` survived: no test at the boundary"), named where the
  developer can act on it — C7 evidence without hand-curated mutants.
- Some faults are equivalent (they do not change behaviour); a survivor is a hint to look, not proof of a gap.
- Code without a `# trace: OP-…` function, or without conditions or constants, gets no fault; the card says so.
- Adds seconds to P5: 56 faults for 14 passing requirements of the crossword project in 14.5 s, 4.4 s for the to-do
  list (9 requirements); each fault < 3 s on its own.
