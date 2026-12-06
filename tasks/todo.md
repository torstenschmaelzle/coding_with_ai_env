# Clean-up plan: one pipeline (2026-12-06)

Status: IMPLEMENTED on feat/one-pipeline (2026-12-06), tests being reworked. Approved by the developer, plus the
architecture steps 1–7 from the research (see ADR 0035):
- [x] 0 clean-up: one mode, one call per agent, no tool loops, dead paths and prompts deleted
- [x] 1 design_conflict tickets: no class ID as target; whole-design change seeded by the classes
- [x] 2 RepairAgent writes go through the design merge (names, signatures, traces)
- [x] 3 beyond-code-level changes go upstream as design tickets; the bug/code ticket waits (blocked_by) and is
      re-queued when the design ticket is deployed
- [x] 4 every ticket triaged by the ChangeAnalyst with the whole project; developer confirms a different kind
- [x] 5 wrong-kind exits (requirement→bug, design→code, not reproduced→requirement), once per ticket
- [x] 6 P3 for every design-changing ticket, scoped to the change, ≤3 rounds; P5 repair ≤4 rounds with progress rule
- [x] 7 static checks: undefined names + unsafe code after every code write; P6 design/code agreement, safety,
      requirement coverage
- [x] suite ported to the one-call prompts (see the last full run in the commit message)
- [x] diagrams: deployment draws only node-to-node paths, manifests inside the artifact; class diagram cleaner,
      routes on their own line; Fit / Actual size toggle in the UI
- [ ] provider list trimmed to the DeepSeek profile; remaining env switches as constants
- [ ] live verification: new app + the four ticket kinds

## 0. Baseline
- [ ] Commit the current working state (run 13) on `feat/code-whole-file` as ONE local snapshot commit, so every
      later step can be compared and reverted. Local only, no push.
- [ ] New branch `feat/one-pipeline` from it; all clean-up happens there in small commits.

## 1. One mode: delete the switch, keep the path that worked
- [ ] Remove `ENV_LEAN` / `lean_mode()` and every `if lean … else …` (22 places in graph.py): the lean branch stays.
- [ ] Remove the `one_call` flags of CodeAgent, TestAgent, RepairAgent.
- [ ] Remove `ENV_REPAIR`, `RunManager(repair=…)`, `ENV_TOOLS`, `ENV_MAX_TESTS_PER_REQ`; output cap, deadline and
      run budget become constants in one place (llm/config.py).
- [ ] One repair cap: 2 rounds (delete MAX_TEST_REPAIR_ROUNDS = 4 / MAX_REPAIR_ROUNDS).

## 2. Delete the code paths only the other mode used
- [ ] Design per view: DesignAgent.generate/revise per view, _sequences_per_use_case; prompts design.use_cases,
      design.domain, design.classes, design.sequences, design.states, design.deployment, design.check,
      design.assess; the change-set cascade (_assess_and_revise); LLM conflict check; verifying P3 rounds.
- [ ] Code per class: fill_class, _ask, change_class, entrypoint, _repair_assets, per-class generate,
      class_context, ClassCode/MethodBody; prompts code.class, code.entrypoint.
      → P7 changes and design-driven regeneration use the one call as a CHANGE (current files + request).
- [ ] Tests per requirement and kind: _one, _per_requirement, PROMPTS, CHUNK; prompts test.cases, test.unit,
      test.scenario, test.system; fix_tests + test.fix. Keep `regression` (P7). derive.py: plan only what is used
      (acceptance, boundary/negative from rules, one system case), cap 3.
- [ ] Split repair: FailureAnalyst (failure.py, failure.analyse.md), _repair_round (288 lines), the RepairAgent
      tool loop and repair.session.md.
- [ ] Tool loops: if the ChangeAnalyst also works with full context in one call, delete the tool machinery
      (tools/box.py, catalog tool steps, registry, LLMClient._tool_rounds, per-step token/$ budgets). The two
      checked writers (write_file, set_aside_test) stay as plain functions.
- [ ] Yesterday's drift-repair button: _repair_drift, the UI section, adapters/llm_structure.py,
      drift.structure.md. The deterministic drift CHECK stays (traceability evidence).
- [ ] Optional modes (decision needed): seeded-fault mutation check; the model list (13 profiles); deploy_mode.

## 3. Yesterday's small fixes: keep what the working path uses, drop the rest
Keep (generic, on run 13's path): the clock patch redirect and the client fixture keeping app.clock; the guard
against test doubles; stdlib imports in tests; visible page text in assertion messages; the adapter's duplicate
parameter merge; the form check in P6; web API parameters; other_client; the lost-trace guard; effort + output cap
for one-call steps; P1 1–3 criteria; the small-design and session-cookie rules.
Drop (only served deleted paths): the FailureAnalyst placeholder validator and LEAN_FULL_CODE; the rule edits in
code.class / code.entrypoint / test.cases / test.unit / test.system (already in the one-call prompts).
Trim: run anecdotes in comments become one-line WHY comments; the failure log keeps the history.

## 4. Tests
- [ ] Delete the tests of deleted paths; rewrite the flow tests (tests/orchestrator) on fakes for the one-call
      prompts (design.all, design.critique, code.all, test.all, repair.oneshot); conftest without ENV_LEAN.
- [ ] Every remaining behaviour keeps a test; suite green after every commit.

## 5. Docs
- [ ] ADR 0035 "One pipeline" (merges 0033 + 0034); mark 0014, 0016 §5, 0017, 0020, 0025, 0026, 0028 (tool loop)
      and 0031 superseded. README + architecture page: the pipeline as it is. Regenerate criteria-evidence and
      traceability.

## 6. Git hygiene (local only)
- [ ] Remove the worktrees whose branches are fully contained (-models, -reconcile, -repair, -ui); the two missing
      commits of feat/demo-hardening are already in the working state.
- [ ] Merge feat/one-pipeline into main locally at the end — never pushed without asking.

## 7. Verification
- [ ] Full suite, then all three scenarios end to end on the cleaned code: task CLI, Kaffeekasse, Room booking.
- [ ] The three P7 tickets (requirement, design, bug) on one app, because the P7 code path changes.
- [ ] Generated tests rerun by hand, apps used by hand (two browsers for log-ins). Cost checked on OpenRouter.
