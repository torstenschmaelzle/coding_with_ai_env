# Verified repair, a seeded-fault loop and reliable tickets — design

- **Date:** 2026-12-10 · **Status:** draft, for approval · **Approach:** A (see below), chosen by Torsten
- **Builds on:** ADR 0035 (one pipeline). Becomes ADR 0036 when implemented.
- **Deadline:** code submission 2026-12-16; three clean showcase runs must fit before it.

## 1. Why

Room booking was run about 18 times. The presentation run was driven by scripts that approved every gate
(`drive_ticket.sh` approved a P4 gate whose import check had failed) and was rewound with `git reset` and cut
checkpoints. That is not a system we can submit. Two analyses of all runs (36 stuck episodes in P4–P6, 71 tickets
in P7) show why:

| Root cause | P4–P6 episodes | P7 tickets |
|---|---|---|
| Our own environment code (merge, skeleton, fixture, path filter, planner, our prompt examples) | 14 (≈17 with planner/prompt) | most stops of requirement tickets |
| Agent could not see the evidence (cut-off output, real page, real form values) | 4 | 9 of 14 regression tests reproduced nothing |
| Missing framework knowledge | 6 | self-built `TestClient`, guessed routes |
| Artefacts contradict each other / wrong kind | 4 | triage flip-flops, P3 repeats findings |
| A test asks what no requirement says | 4 | |
| Model limits / budget | 4 | 3 runs stopped by budget |

Three structural causes sit behind these rows, and every past fix treated one symptom:

1. **The agents decide without evidence.** The RepairAgent sees the last 2 500 characters per failure and cannot
   check a guess before the round ends; the TestAgent writes system and regression tests without ever seeing the
   real pages.
2. **When our own code is wrong, no agent can say so.** The 5 Dec RepairAgent diagnosed the clock-fixture bug in
   round 4, but it may not change `conftest.py` and has no answer "the environment is wrong", so it looped.
3. **What we learned lives as scattered prompt rules,** and each rule was added after one failure.

Plus two gaps that make the system look worse than it is: surviving seeded faults lead to nothing, and five ticket
paths (code ticket, free-text design ticket, drift repair, upstream blocking, wrong-kind exits) never ran on the
current pipeline.

## 2. Goals, non-goals, anti-goals

**Goals**
- A showcase runs from the description to a deployed app plus four tickets (requirement, design, code, bug) and a
  hand-edit drift repair, with **no rewind, no hand fix, no gate approved blind**.
- An agent that cannot fix something says why, with evidence, and the run stops there (it does not loop).
- Seeded faults that survive lead to new tests that are proven to catch them (C7 evidence).
- A grader can defend the design: one call per agent, the system gathers evidence and checks every answer.

**Non-goals**
- No free tool loops (ADR 0035 stays; approach B was not chosen).
- No new model or provider; DeepSeek through the lab key stays the default.
- No new phases, UI redesign or new showcase domains.

**Anti-goals** (a failure even if it "works")
- A fix that makes a red test green by weakening it.
- Any new deterministic step that silently changes or drops what an agent wrote (lesson of 2026-12-06).
- A green run that needed the developer's Claude session to find the bug.

## 3. Constraints

- **Model and cost:** DeepSeek V4.1 Flash only, $10/day OpenRouter budget, about 32–64 k output tokens per answer.
- **Time:** about 2 days to build, 1 day for the showcase runs.
- **Project rules:**
  - Zero failing environment tests.
  - Every new module carries `# implements:` and its tests carry `@pytest.mark.req`.
  - `docs/code-structure.md` is updated.
  - Failure-log rows are added.
- **No hand fixes in live runs:** if an agent cannot fix it, the run stops and we report it.

## 4. Approaches considered

| | Approach | Trade-off | Decision |
|---|---|---|---|
| A | Keep one call per agent; the system gathers evidence before each call and checks each answer with a bounded predict-and-verify step | Fits ADR 0035 and the cheap model; the agent still cannot explore freely | **Chosen** |
| B | Give the RepairAgent tools (run a test, read a file, run a snippet) like Claude Code | Most "agentic" for C4, but tool loops with DeepSeek ended at their caps before; only works well with a stronger model the lab key does not allow | Rejected |
| C | A, with B as an escalation after two failed predictions | Best C4 story, most work | Rejected for time; can be named as future work |

## 5. Design

Priority: **M** = must have before the showcase runs, **S** = should, **C** = could.

### D1 Evidence pack for every failing test (M)

The system builds the evidence; no agent call.

- **Group by failure site, not by module.** The key is the exception type plus the innermost frame in `03-code/`,
  or in the test if there is none. Today groups are per requirement module, which mixed a test-arithmetic error with
  a code bug (Kaffeekasse 12-04).
- **Re-run each group's first test alone** with `--tb=long --showlocals`. Keep:
  - the assertion operands, through the existing `pytest_assertrepr_compare`;
  - the last HTTP requests the test made (method, path, form data, status) and the visible text of the last page,
    recorded by the generated `conftest.py` through a thin wrapper around the `client` fixture;
  - the exception with the frames inside `03-code/`.
- **Budget:** about 4 000 characters per group. Keep the head of the traceback (where it was raised) and the
  operands; cut the middle, never the start.
- The pack replaces `failures_text` for the RepairAgent and is the `evidence` for P7 regression tests and fixes.

### D2 Predict and verify inside a repair round (S)

- The RepairAgent's answer gains, per changed file, `predicts: [TST-…]`: the failing tests this change makes pass.
- The system applies the round in a scratch copy of the project and runs the whole suite there.
- If a predicted test still fails, or a passing test breaks, the agent gets **one follow-up call in the same round**.
  The follow-up holds what it predicted, the actual outcome and the new evidence pack for those tests, and the
  agent answers with corrected files. At most two follow-ups per round; then the round is judged as today.
- Only a judged round is copied into the project. The existing guards stay:
  - the ratchet (a round never makes it worse);
  - the per-file salvage;
  - the four-round cap.
- Every follow-up is one logged call, so the design stays "one call per step" with a check between steps.

### D3 "The environment is wrong" and no silent refusal (M)

- New `remaining` kind `environment_fault`, with `file` (for example `04-tests/conftest.py`, the merge, a guard) and
  a reason that cites the evidence.
- The system stops the repair series and shows on the gate "environment problem: …". It also appends the fault to
  `.env-run/environment-faults.jsonl`, which feeds the failure log.
- Every deterministic refusal is listed in the next call's input with its reason, and also in the gate: a merge
  refusal, a path filter, a dropped import, a dropped test.
- `app/db.py` case (CR-007): a new module inside `03-code/app/` that no class owns is written. It is reported as
  informing drift ("module not in the design"), not dropped.

### D4 Seeded-fault loop (M)

The fault seeding in `testing/mutants.py` stays. After P5 is green and the strength check has run:

1. Collect the surviving faults: at most 2 per requirement and 12 in total, compare and boolean faults first.
2. Make **one TestAgent call (`test.kill`)** with every survivor. For each fault it gets:
   - the fault as a one-line diff, the function it sits in, and the requirement with its criteria;
   - the existing tests of that requirement.

   For each fault it returns either a new test traced to a criterion, or `equivalent` / `beyond_requirements`
   with a reason.
3. **The system verifies each new test.** It must pass on the real code and fail with the fault applied (using
   `apply_fault` in a scratch copy). A verified test joins the requirement's module. An unverified one is dropped,
   and its reason is shown.
4. Re-run the strength check and record the score before and after, per requirement.

- **Limits:** one round, never blocking.
- **What the P5 summary and gate show:**
  - "faults caught: 26/38 → 35/38";
  - for each new test, the fault it catches. That is the C7 demo "a test failing on an injected bug and passing
    after the fix", produced by the system itself.
- **UI:** keep the per-requirement chip and the list of survivors. The uncommitted change to
  `src/env/ui/templates/_tests.html` removes them; we confirm with Torsten before reverting it.

### D5 One playbook and one known-good example (M)

- `src/env/agents/prompts/playbook.md` holds about 10 rules drawn from the failure log. Each rule is two lines plus a
  snippet:
  - `TemplateResponse(request, name, ctx)`;
  - tests use the `client` fixture, never their own `TestClient`;
  - the time only through `app.clock`;
  - real classes, no mocks of app classes;
  - page apps use GET/POST forms;
  - the login comes from each request's cookie;
  - a boundary value is the next valid value beyond the limit;
  - seeded data exists, so ids are not 1;
  - and the rest of the list.
- `src/env/agents/prompts/reference/` holds one tiny app (a page, a form, POST and redirect, a clock, a login) with
  its tests written the way generated tests must be.
- **An environment test runs the reference app's tests,** so the example is proven to work.
- The playbook and the reference go into `code.all`, `test.all`, `test.regression`, `test.kill` and
  `repair.oneshot` through one `{playbook}` slot. The same rules are deleted from those prompts, so there is one
  source.

### D6 The TestAgent sees the real app (M)

- Before `test.all`, `test.kill` and every `test.regression`, the system starts the app with `start_app`. It fetches
  every page route anonymously and, where the code seeds users, once per role through the app's own login form.
- From each page it extracts a **page map**:
  - the visible text;
  - every form (action, method, fields, preset values, select options);
  - the links.
  The map is capped at about 6 000 characters.
- For a bug ticket, the pages the report names come first.
- If the app does not start, the map says so with the error. That is evidence too.
- This addresses the main P7 failure: regression tests that guessed routes, value formats and the login flow.

### D7 A bug fix must pass more than its own test (M)

- **A P6 check submits every page form the way a browser does,** blocking on a 5xx or a traceback:
  - it fills preset values, the first select option, and a type-based default for each empty field;
  - it keeps the session cookie;
  - it follows redirects.
- **The JavaScript gets a syntax check:** inline scripts go through `node --check` when Node is installed.
  Otherwise the check is skipped, and the gate says it was skipped.
- A bug ticket closes only when its regression test, the whole suite and P6 are green. That rule already holds for
  the suite; it is new for the form check.

### D8 P3 remembers decisions; marks the DesignAgent disputes are dropped (S)

- A finding the developer applied or dismissed is stored with its element and its rule or category key. A later
  critique gets the decided list, and the system drops a finding with the same key on the same element.
- Today "AC-006 Invalid date" and "only one sequence" come back in every round.
- When the DesignAgent answers "no change needed" for a marked item, the mark is cleared with that reason, so it
  does not travel on to P4 and P5. In the equipment ticket, 4 marks were disputed and 9 of 14 test modules were
  rewritten anyway.

### D9 Stable triage, agent-filed tickets as suggestions (S)

- The kind the developer confirms is stored on the ticket. It is not triaged again unless the developer presses
  "retriage". This prevents the flip-flop after the rewind.
- A ticket the system or an agent files starts as **suggested**. It appears in its own list with accept and dismiss
  buttons and is not counted as open. Today 21 such tickets sit open and never run.
- `blocked_by` gets a test that drives a code ticket into an upstream design ticket and back. It never fired in a run.

### D10 A ticket-path run before the showcases (M)

- `scripts/ticket_paths.py` is a headless driver on the Kaffeekasse test bed. Each path starts from the saved
  post-P6 state (see Torsten's answers). It files, in order:
  - a requirement change;
  - a free-text design change;
  - a code change;
  - a bug with a vague report;
  - a hand edit of a class file, repaired once design-from-code and once code-from-design;
  - a ticket that is rejected;
  - a ticket that is undone.
- **It checks at each gate what is expected instead of approving blind.** For example, it refuses a P4 gate whose
  import check failed.
- It runs live once (about $1–2) and records the LLM cache. The recording also gives replays of real model answers,
  for testing our merge and skeleton code against what DeepSeek actually writes (lesson 2026-12-06).

## 6. Order and time

| When | Work |
|---|---|
| Day 1 | D5 playbook + reference, D3 environment fault + refusals, D1 evidence pack, D4 seeded-fault loop |
| Day 2 morning | D6 page map, D7 form submit, D10 driver; first live ticket-path run, fix what it finds |
| Day 2 afternoon | D2 predict-and-verify, D8, D9 (only if day 1 held) |
| Day 3 | Three clean showcase runs; artefacts, RUN-LOG and QUALITY into `showcases/`; ADR 0036; failure-log rows |

If time runs short, the S items are dropped and named as future work in the report. The M items are what makes a
run work without a rewind.

## 7. How we know it worked

- **Showcases:** each one is deployed with four ticket kinds and a drift repair, and its RUN-LOG states every gate
  decision.
- **Rewinds and hand fixes:** zero. A stop because of an environment fault counts as a finding, not a failure, and
  is documented.
- **Seeded faults:** the caught share rises after the loop, and at least one verified fault-killing test exists per
  showcase.
- **Regression tests:** they reproduce the bug on the first filing for the vague report in D10.
- **Repair:** the number of repair rounds and follow-ups per run is logged, so the report can compare them with the
  18 earlier room booking runs.

## 8. Calls settled after the builder check (Claude's calls, for Torsten to check)

1. **An environment-fault claim is checked (D3).** The system accepts `environment_fault` only when:
   - the named file is one the agent may not change (`conftest.py`, the merge, a guard, the skeleton);
   - and the cited evidence appears in the evidence pack.

   Otherwise it counts as `unsolved`, so the cheap model cannot use it to escape a hard failure. An accepted fault
   stops the repair series at the P5 or P7 gate (the run does not end).
2. **Only side findings start as suggested (D9).** A ticket the current work waits on stays open and blocking: the
   `design_gaps` upstream ticket (`blocked_by`), and a `spec_ambiguity` / `design_conflict` that marks a group
   `needs_developer`. "Suggested" covers the rest: set-aside notes, CodeAgent "needs operation" remarks, smoke and
   test-run reports.
3. **The seeded-fault score (D4):**
   - **Denominator:** survivors judged `equivalent` or `beyond_requirements` leave it, and are shown separately
     ("35/36 caught, 2 judged equivalent").
   - **When it runs:** on every P5 pass, but only for requirements that pass and that the current pass touched
     (all of them in the first P5, the affected ones in a ticket). That keeps it to one call per pass.
   - **The test cap:** verified kill tests may exceed the cap of 3 tests per requirement. They are marked as
     strength tests.
   - **Review:** a module gaining a system-verified kill test keeps its approval; the gate lists the new tests.
4. **Predict and verify, small version (D2).** The scratch copy serves only the predictions and the follow-up calls.
   The final answer is written in place and judged by today's snapshot, ratchet and salvage, unchanged.

5. **Resuming after an environment fault is recorded, never hidden.** The run stops at the gate. We fix the
   environment, restart the server at that gate, and continue with "repair again". The event log records the stop,
   the fault, the environment commit that fixed it, and the resume. The showcase RUN-LOG then lists it under "what
   failed and why". Section 4 of the project requirements asks for exactly this, and the environment's git history
   shows the fix commit anyway.

## Torsten's answers (2026-12-11)

- **Showcases:** not chosen yet; the environment is fixed first.
- **The D10 test bed is Kaffeekasse** (Claude's call). It is a small web app with pages, forms, persistence and
  money rules. Earlier runs gave realistic tickets for it ("coffee with milk", the monthly-overview bug). It is
  built once live on the new code, up to P6, and that state is saved.
  - **The ticket paths:** each one starts again from the saved state (restored checkpoints plus the project's git),
    so each ticket path can be tried and fixed without paying for a rebuild.
  - **Login:** Kaffeekasse has none, so D6's login path is covered by unit tests only.
- **Restoring a saved state is allowed only for testing the environment, never in a final showcase run.** A
  showcase runs once from its description; any stop and resume is recorded (call 5).
- **Resume after an environment fault:** allowed, recorded as in call 5.
- **Seeded faults:** they stay and gain the fix loop (D4). The uncommitted change to `_tests.html` that removed the
  chip and the survivor list is reverted. The gate then also shows the new kill tests.

## 9. Left to the builder

- The grouping key details (D1), and how the HTTP recorder wraps the `client` fixture without changing what tests
  see.
- How the seeded login credentials are found (D6): from the code's seed function or from the requirement
  assumptions. If neither yields them, the page map is anonymous only.
- The type-based defaults for form fields (D7).
- The finding key for P3 memory (D8): the critic's rule or category plus the element id is the starting point.
