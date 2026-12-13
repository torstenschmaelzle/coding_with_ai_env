# 0025 — Test plan from requirements and design: boundary, negative, unit, scenario and system cases

- **Status:** Proposed
- **Note:** Amended by [ADR 0037](0037-three-rounds-and-one-test-per-criterion.md): the plan writes one test per acceptance criterion plus one end-to-end test per requirement; boundary, negative and unit cases only for a requirement without criteria.
- **Date:** 2026-12-02
- **Deciders:** Torsten (to confirm with the group)
- **Discussion:** to-do app run of 2026-12-02 (17 requirements → 17 generated tests, "Add task" untested without a warning)
- **Affects criteria:** C7, C1; ENV-40, ENV-41, ENV-43; extends ADR 0008 (oracle firewall), keeps ADR 0013 (output contract)

## Context

The brief asks for tests "from requirements **and** design (one per use case, sequence scenarios)" (P5, ENV-40).
`derive_test_plan` planned exactly one case per acceptance criterion, so a small app got one test per requirement:
no unit test per operation, no boundary or negative case, nothing per sequence diagram or use case, and a
requirement without criteria (the most basic one, "Add task") got no test and no warning. Seeded faults (ADR 0022)
survived for the same reason. The principle that no LLM decides *what* is tested must stay.

## Options considered

1. **Ask the TestAgent for "more tests"** — cheap, but the LLM would decide what is tested; neither reproducible nor
   traceable, and nothing guarantees coverage of operations or scenarios.
2. **Mutation-guided generation** (write tests until seeded faults are caught) — strong, but expensive (pytest runs
   per fault and round) and still says nothing about scenarios or use cases.
3. **Derive more case kinds deterministically from the model**, each with its oracle quoted, and give the TestAgent
   one prompt per kind.

## Decision

Option 3 (`env/testing/derive.py`, no LLM):

- per acceptance criterion the acceptance case, a **boundary** case when it names a quantity or limit (a number, "at
  most", "more than" …), a **negative** case when it promises an outcome (not a rejection);
- per business rule of the requirement (derived from it; or, when no requirement derives it, carried by an operation
  that realises the requirement) a **negative** case and, for a comparison, a **boundary** case;
- per operation of a design class (interfaces and abstract operations skipped) a **unit** happy-path case and one
  case per referenced rule violated;
- per sequence diagram one **scenario** case per path: the main path, or each guard of its `alt` fragments;
- for a web app one **system** case per use-case flow (main and each alternative) through FastAPI's `TestClient`.
  "Web app" is decided by the code, not the model: the routes are read from `app/main.py` / `app/web/*.py` with `ast`
  (`env/testing/webapi.py`: method, path, handler parameters, request model fields — never bodies). The generated
  conftest gets a `client` fixture that re-imports `app.*` per test, so module-level state never leaks between tests.

Every case belongs to ONE requirement — the one a referenced rule derives from, else the most directly traced one
(operation → rule → class → concept → sequence/use case) — so the layout stays one module per requirement
(`04-tests/test_req_NNN.py`), the P5 review items, `req_status`, seeded faults and P7 regression tests are unchanged.
`TestCase.verifies` lists the requirement first, then the oracle and design elements (OP-, SEQ-, UC-, BR-), so the
impact analysis marks a module suspect when one of those changes. A requirement nothing reaches is reported as a
warning and stays "untested". The TestAgent makes one call per requirement and kind (`test.cases`, `test.unit`,
`test.scenario`, `test.system`), at most 8 cases per call, in parallel; acceptance cases keep their index (criterion
*i* is case *i*), so cached and scripted answers stay valid.

Every generated body is checked for undefined names (after its module's imports, its own bindings, the pytest
fixtures and builtins): a stdlib module the tests may import that is used as `name.attr` gets its `import name`; a
test with any other undefined name is dropped with a warning (it could only fail with a `NameError`, a test bug the
to-do run reported as an app failure) and its planned case shows up as "without a test".

## Consequences

- A small app gets several times more tests (room-booking fixture: 2 criteria → 14 planned cases; before: 2), with
  levels `unit`, `scenario`, `integration` (system) and techniques visible in the model.
- More LLM calls and tokens in P5 (per requirement up to four kinds) and longer pytest and seeded-fault runs.
- The boundary/negative heuristics are keyword based; a criterion without a number gets no boundary case. If they
  miss too much or plan nonsense cases, an LLM-proposed but developer-approved plan would supersede this ADR.
- Routes registered with `include_router(prefix=…)` are listed without the prefix; system tests then fail visibly.
