# 0034 — One call each for the code, the tests and every repair; a few tests per requirement

- **Status:** Superseded by ADR 0035
- **Date:** 2026-12-06
- **Deciders:** Torsten, Valeria (to confirm)
- **Affects criteria:** C4, C5, C6; ENV-30, ENV-31, ENV-40, ENV-41, ENV-42, NFR-06
- **Revises:** ADR 0025 (one test call per requirement and kind), ADR 0028 (repair tool loop), ADR 0031 (one code
  call per class). Builds on ADR 0033 (lean pipeline).

## Context

Room booking (the hard scenario) failed ten times in a row after P4. The runs of 5–6 Dec show why:

- **P4** made one call per class plus one for the entry point. Each call saw its own class and the signatures of the
  others, not their behaviour, so the parts did not fit together (a service that expected a repository method that
  the repository wrote differently, pages without the forms for their actions).
- **P5** made about 40 parallel calls and planned 110–137 tests. Each call decided for itself how to set the app
  up, so the tests disagreed with each other and with the code. Many of them asserted variations no requirement
  asked for.
- **Repair**: the FailureAnalyst saw a traceback and the CodeAgent saw one class. The tool-loop RepairAgent read
  files one by one and reached its round cap before it had changed anything.

The model can write a small app like this in one answer when it sees everything at once. What made it fail was the
splitting, and the number of things that had to agree.

## Decision

In lean mode (the default, `ENV_LEAN=1`):

1. **P4: the whole app is one call** (`code.all`). That call gets the requirements with their criteria, the use
   cases, the main sequence, the deployment, the interfaces and the skeleton of every designed file, and it writes
   every file. The design stays the contract on names: each class file is merged into its skeleton, so class
   names, signatures and `# trace:` comments come from the design (`merge_class_file`). Deterministic checks
   follow: design names, designed routes, templates and paths. Only if they find something does one more call get
   the problems and the current files, and it returns only the files it changes.
2. **P5: all tests are one call** (`test.all`), with **at most 3 planned cases per requirement**
   (`ENV_MAX_TESTS_PER_REQ` overrides this). The acceptance criteria come first, but for a web app one end-to-end
   case through the pages always keeps its place. The P1 prompt asks for 1–3 criteria per requirement. The cheap
   deterministic guards stay: no mocks of app classes, the clock patch, undefined names, and assertions the design
   contradicts.
3. **Repair is one call** (`repair.oneshot`) with every failure, the whole code and the whole tests in view, plus
   earlier rounds. It returns complete files and says who is wrong (the code, the test, or a test that goes beyond
   its criterion). These are written through the same checked `write_file` / `set_aside_test` that the tool loop
   used, with paths limited to `03-code/` and `04-tests/`. Python must parse, and the environment's `conftest.py`
   cannot be changed. The rest of ADR 0028 stays: removed tests are restored, regression tests are protected, and
   tickets come from `remaining`.
4. **P2** asks for a small design (about 4–8 classes, one service that owns the rules) and state machines only
   where a status really changes over time.

Full mode (`ENV_LEAN=0`, and the test suite) keeps the per-class, per-requirement and tool-loop paths.

## Consequences

- One P4 call, one P5 call, and one call per repair round. The number of calls no longer grows with the number of
  classes or requirements.
- Fewer tests check less. Each test that remains traces to a criterion, so a red test is more likely to mean a
  real defect.
- A very large app could be too big for one answer (32 k output tokens). The scenarios of this course stay below
  that. If an answer is cut off, it fails as invalid JSON and is retried.
