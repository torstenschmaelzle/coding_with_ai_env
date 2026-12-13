# 0026 — Repair until green: P5 and P6 repair on their own, with stopping conditions

- **Status:** Proposed
- **Note:** Amended by [ADR 0037](0037-three-rounds-and-one-test-per-criterion.md): every repair loop runs up to three rounds and ends early only on success; after that the developer decides.
- **Amends:** [ADR 0015](0015-working-deployment-tickets-and-reproduce-first.md) §1 (repair loop inside P6)
- **Date:** 2026-12-02
- **Deciders:** Torsten, Valeria (to confirm)
- **Discussion:** to-do run of 2026-12-01 (7 of 17 generated tests red; see the `ai-tool-log` rows of 2026-12-02)
- **Affects criteria:** C1, C4, C7; ENV-41, ENV-42, ENV-51, ENV-60, NFR-06

## Context

In the to-do run 7 of 17 generated tests failed. P5 only ran the tests and showed the result: it had no repair
at all. P6 blocked the approval (ADR 0015) but repaired only when the developer clicked, at most two rounds, and
each round changed **one** file — seven failures in four files could never be fixed that way, so the run ended
in "ship anyway". The developer's requirement: *the system should not stop until the tests pass* — fixing code
or tests on its own, and handing control back only when it really cannot, with a clear explanation. The agents
lecture and NFR-06 still require stopping conditions and a hand-back.

A second defect showed up on the same path: a ticket being fixed closes only in `commit_p6` when the deployment
passes. After "ship anyway" a ticket whose change *was* deployed (e.g. a design rename) stayed `fixing` forever.

## Options considered

1. **Raise the P6 cap only.** Two lines, but P5 still shows red tests without trying, one file per round stays
   the bottleneck, and every round still needs a click.
2. **One autonomous loop for everything in P6** (P5 unchanged). The developer approves P5 test modules that are
   red, and P6 then rewrites them — the review of P5 would be about tests that are about to change.
3. **Repair where the failure shows up (P5 and P6), automatically, several files per round, bounded by explicit
   stopping conditions; then the gate with an explanation per failure.**

## Decision

Option 3.

- **Groups, not one file.** Failing generated tests are grouped per requirement's test module (a regression
  test on its own; the app's own checks — start, use-case calls — are one group in P6). The FailureAnalyst
  analyses each group (its traceback is located down to the design element, now also in pytest's
  `path:line:` form). Then all fixes of the round are applied together: one CodeAgent call per code file
  (fixes of several groups merged), one call for the glue, one test rewrite per requirement.
- **Remedy per classification.** `CODE_BUG` / `ENV_OR_DRIFT` → `CodeAgent.fill_class` for the class, or the
  entry point for glue (ADR 0015; a method the design lacks becomes a design ticket, as before). `TEST_BUG` →
  that requirement's tests are rewritten with the analysis as feedback (the TestAgent still sees only the
  interface). `SPEC_AMBIGUITY` → a requirement ticket (one per ambiguity, not per round), and the group is not
  tried again in this series. A wrong regression test is never rewritten.
- **P5.** After every test run of the `tests` node (first generation, regeneration, update after a change) the
  `tests_repair` node runs rounds before `test_gate`; each round runs all tests again.
- **P6.** `deploy` starts `deploy_repair` on its own while blocking checks fail; each round checks again. The
  gate offers "repair again" (one more bounded series, the developer's decision), "ship anyway" and "reject";
  "approve" stays impossible while a blocking check fails (ADR 0015).
- **Stopping conditions (NFR-06),** checked after every round: all green · `MAX_TEST_REPAIR_ROUNDS` /
  `MAX_REPAIR_ROUNDS` (4 each) · no progress (the same failures per group as before the round) · only groups
  left that need the developer (ambiguity, wrong regression test) · the LLM budget is exhausted (the round
  stops; no error gate, the developer gets the phase's gate with the reason). Every round is a `repair_round`
  event; the stop is one too, with `stopped`.
- **Explanation.** P5 shows the rounds, what changed, the stop reason, and for each requirement what was
  tried (classification, cause, action); P6 lists every round with its groups.
- **Code changed in P5 stays reviewable.** The changed files lose their P4 approval and appear at the P5 gate
  as items "Code repaired in P5" — the same file item, approved by content hash into `code_approvals`. P5
  cannot close while one is unapproved. This keeps the run in P5 (no detour back to P4 and a second test
  generation) and still never lets unreviewed code pass. Code changed in P6 is listed at the P6 gate per
  round; approving the deployment accepts it (as before).
- **Ship anyway and tickets in work.** `commit_p6` after "ship anyway" closes a `fixing` / `verified` ticket
  whose change is in the deployment when the failures do not concern it: no failing test of a requirement in
  its seeds / impact / target, its regression test passes, and no located frame is in a file it changed or an
  element it touches. A failure that cannot be located (the app does not start, no frame) concerns every
  ticket. A concerned ticket stays in its state with a history note naming the bug ticket whose fixed
  deployment closes it; the P7 gate tells the developer both.

## Consequences

- A run reaches green without clicks when the agents can fix it; when not, the gate says why per failure.
- More LLM calls per failing run: at most (groups + files + rewrites) × 4 per series. The budget stop and the
  no-progress stop keep a hopeless series short.
- The no-progress signature counts failures per group, not test IDs (a rewrite gives new TST IDs): a round
  that swaps one failure for another in the same group counts as no progress.
- P5 test modules a repair rewrote, and repaired code files, need approval again.
- Wrong if: repairs flip-flop (fix A breaks B) until the cap in many runs — then a round must also be rejected
  when it breaks a test that passed before (as P7's `bug_fix` does).

## Amendment (2026-12-02, live run): a round never makes things worse

The first live run with this loop went 99 → 90 → 105 → 61 passing tests: every round was kept. Code, tests and model are now saved before each round (`.env-run/before-repair/`); a round that leaves more failures than before is undone and ends the series ("made it worse … — its changes were undone").

In P6 "worse" is judged in order: first the failed app checks (does it start, does the home page load), then the failing tests (`repair_score`, `made_worse`). The next live run fixed the crashing home page in one round but 12 more tests failed (43 → 55); counting everything as one number undid the round and shipped an app that did not run. The failure groups of a round are analysed in parallel (8 at a time): one at a time, a round with 10 groups took 50 minutes.

A round is not kept or undone as a whole any more: `salvage_repair` puts back each code file the round changed — and its rewritten tests together with the model, which hold the same TST elements — on its own, and keeps a revert only if fewer checks/tests fail. The fifth live run showed why: every round fixed some tests and broke others (40 → 56, 29 → 42), and undoing whole rounds kept neither. The full undo stays as the last guard.

## Amendment (2026-12-03, eighth live run): failing tests are repaired in P5 only

P5 stopped with 10 failing tests after four rounds; the developer went on, and P6 started the same repair rounds for the same failures. P6 found nothing new, and each round took about 25 minutes. Testing and deployment had no clear boundary:

- **P5 repairs the tests.** It is the only phase that repairs failing generated tests. When its series stops, its gate offers "repair again" (one more bounded series; the earlier rounds are kept under `repair.earlier`). Approving with failing tests is allowed but never silent: `commit_p5` opens one bug ticket (`source: test_run`) that lists the failing requirements. While that ticket is open, no second one is opened.
- **P6 checks that the app is deployable:** it renders the deployment files, starts the app, and checks health, pages and use-case calls. It still runs the generated tests once, as a non-blocking check "generated tests pass" that is reported at the gate. A P6 repair round works only on the app itself (`deployment_failures`). "Ship anyway" is left for an app that does not run.
- **P7:** a ticket in work closes when its fix is deployed and none of the failing tests concern it. If its own tests fail, it stays in its state and names the `test_run` ticket.

The eighth run also showed why a round was slow. Single calls wrote 8 000–26 000 tokens at about 10 tokens/s on a slow OpenRouter host: one `code.class` call took 24 minutes. httpx's timeout bounds only the gap between bytes, and OpenRouter keeps the request alive with blank lines, so nothing cut it off. Three changes:

- every attempt now has a total deadline of 180 s and is then retried;
- OpenRouter is asked for the model's fastest host (`provider.sort = throughput`);
- the ledger records each live call's `seconds`.

## Amendment (2026-12-03, expense tracker run): no failing test is approved or deployed

This replaces the part of the previous amendment that allowed going on with failing tests. In the expense-tracker run, P5 was approved with 33 of 130 tests failing (a `test_run` bug ticket was opened), and P6 deployed the app because the test check no longer blocked. The developer's rule is "no failing tests". The failure log of 2026-11-20 already records the same mistake, a non-blocking P6 test check.

- **P5 is not approvable while a test fails or did not run.** The gate offers no "approve". An approve sent anyway leaves the phase open and says so. Every failing test must end in one of three ways: the code is fixed (repair, repair again), the test is fixed (ask for a change, edit), or the test is removed as wrong with a reason (`drop_test`: the function, its TestCase and its traces go; the reason is kept in `test_summary.dropped`, in the review note and in the log). If none of these is possible, the design is changed ("change an earlier phase"). No `test_run` ticket is opened any more.
- **P6 blocks on the tests again but still does not repair them.** "generated tests pass" is blocking. If the app runs but a test fails, the series stops with "tests are repaired in P5, not here", and P6 offers no repair. "Ship anyway" is removed: a deployment is approved only when every check passes, and `commit_p6` then closes every ticket being fixed.

Why the 33 tests could not be repaired. Running the generated tests and replaying the six repair rounds showed three causes:

1. **The design contradicted itself** (22 failures). The class diagram declared `ExpenseService.add_expense(...) -> Expense`, and the sequence diagram had the service return a `PageView` in every branch. The same contradiction existed for `load_log` and `delete_expense`. The code followed one view, the tests both, so no code could pass. The new consistency rule **L6** (ADR 0017) catches this in P2: a return arrow that names a model type must name the type the called operation declares. On the real model it finds exactly these three operations.
2. **Tests asserted what the design does not say** (3 failures): `assert service.log is None`, where the design types `log` as `ExpenseLog`. The TestAgent now removes an assertion that an attribute is None when the design types that attribute as never None (`env.testing.edit`). A test with nothing else to check is dropped, and both are reported.
3. **The repair could not change a method and its callers together.** Fixing `add_expense` to return the `Expense` broke `ExpenseController.add`, which nobody changed. The round went from 33 to 43 failures and was undone, six times in a row, and the real fixes in the same file were undone with it. Four changes:
   - the FailureAnalyst is shown where the application calls the operations in the failure;
   - it names `also` files that must change with the fix, and they are changed in the same round;
   - `salvage_repair` keeps or puts back such files as one unit (`together`);
   - the next round, also after "repair again", is told what was put back and why.

   A new classification, `DESIGN_CONFLICT`, opens a design ticket instead of changing code.

### Addendum (same day, live run on Claude Sonnet 5.5): why the repairs never converged

The expense tracker was run again (L6 fixed the design in P2). Before any repair, 25 of 128 tests failed. The repairs then went 25 → 15 and stopped. Each round broke 25–30 tests that had passed, and every change was put back. Reading the rounds showed five causes, all in the environment:

1. **A repair rewrote the whole file from the empty design skeleton.** `fill_class` got `scaffold(model)[rel]` and never saw the current code, so every method was written anew. The entry point was regenerated the same way. Now every change path (P4 change, P5/P6 repair, P7 code ticket, P7 bug fix) starts from the current code: `CodeAgent.change_class` returns only the methods it changes, `entrypoint(current=…)` sees the current glue files, and `requirements.txt` stays unless a dependency changes. With this alone the series went 41 → 14 → 4 → 3.
2. **The analyst could not read code.** A test that fails on an assertion has no application frame, and `locate_symbol` returned only line numbers for a file, a location or a name. Now the analyst gets the code of the operations the failing tests call, and `locate_symbol` returns source.
3. **What was tried got lost.** The "already tried" note was put in front of the failure text and cut off by `failure[-3000:]`. The prompt stayed the same, and the cache answered with the same fix. Now it has its own prompt section, and it names the tests each put-back fix broke (`broken_by`: the rejected files, kept in `.env-run/rejected/`, are swapped in for one test run). With this the analyst found a fix that keeps both sides passing (124 of 125) and classified the last test as a `DESIGN_CONFLICT` (design ticket).
4. **Salvage granularity.** Coordinated files (`together`) are tried as a whole and in every subset (up to 4 files), and the best result is kept. After a file was put back, its fixes run one per round (`plan_fixes`), so a wrong fix no longer takes the right ones in the same file with it.
5. **An interrupted round was taken as "before".** The server stopped mid-round, and the next round snapshotted the half-done code. A `ROUND-OPEN` marker now rolls such a round back first.

Two tests were removed as wrong, with the reason recorded at the P5 gate. TST-068 contradicts REQ-011. TST-066 expects a corrupt file to show no error and contradicts REQ-014; design ticket CR-002 tracks the SEQ-002 branch it came from. Result: 124 of 124 pass, and the app is deployed. Both wrong tests came from the test planner combining sequence branches into scenarios that cannot happen; that is open.

### Addendum (2026-12-04, Kaffeekasse and Jass-Tisch): verdicts the requirements decide, tests fixed in place

In both runs the repair stalled on failures a developer fixes in a minute. In the Jass-Tisch run, four tests played seat 0 where REQ-002 gives seats 1–4. Over the series, the FailureAnalyst called them a code bug, a test bug, a code bug, a design conflict (it opened a design ticket) and a code bug. In the Kaffeekasse run, it grouped a test with wrong arithmetic together with a code bug, and it went back and forth on a design contradiction. Four causes and changes:

1. **The analyst saw snippets, not the code.** It said "I could not see jass_table.py". A project of up to 40 000 characters (both runs: about 30 000) is now shown whole; above that, the files the failure involves are shown whole.
2. **It did not see the requirement that decides.** "Seats 1–4" is REQ-002's, and the failing tests verify REQ-008. Every requirement is now shown (when they are few), the ones the failing tests verify first. The prompt (v4) adds a rule: when a test and the code disagree about something a requirement states, the side that contradicts the requirement is wrong. A `DESIGN_CONFLICT` is only for two views that disagree with no requirement to settle it.
3. **Each series judged from scratch.** The analyst now gets what earlier rounds decided about the same failures and what came of it (put back, kept but still failing, ticket opened). It may change a verdict only with a reason. This is guidance, not a lock: the wrong design ticket of the Jass run would otherwise have blocked the right fix.
4. **A test bug rewrote all tests of the requirement.** The black-box TestAgent regenerated the module from the plan, with new tests and new mistakes, and the whole rewrite was put back. Now a `TEST_BUG` changes only the failing tests of the group (`TestAgent.fix_tests`, prompt `test.fix`). It gets the analyst's instruction, the requirement and the interface, still no implementation (oracle firewall). Decorators, names, docstrings and TST IDs stay (`env.testing.edit.replace_test_body`). Since such a fix leaves the model alone, `salvage_repair` keeps or puts back each test module on its own. A module that does not import is still rewritten.

**The TestAgent stays black-box on purpose.** It writes tests from the requirements and the design, so the tests check what the app should do, not what the code happens to do. The analyst is the one who reads code and tests together. Its instruction is how a code-derived finding reaches a test, limited to the tests it names.
