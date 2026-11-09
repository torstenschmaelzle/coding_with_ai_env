# Design Session Round 2: Testing & Deployment, cross-review

> **Role:** Testing & Deployment architect · **Date:** 2026-11-09 · **Status:** proposal after reading
> round1-orchestration, round1-artefact-model, round1-consistency, round1-ux-demo. This document replaces my round 1 wherever the two disagree.

## 1. Agreements (adopted as-is)

- **Agents (orchestration §1.2):** `TestDesigner` (1 call per UC, public signatures only, writes `04-tests/**`),
  `FailureAnalyst` (≤ 3 fix→rerun iterations, then hand back) and `Deployer` (≤ 2 build attempts, fixed commands).
  My separate "Test Writer" is dropped, so TestDesigner does both the plan and the test code. I add two caps: at most **10 Analyst calls per
  run**, and the same failure signature twice in a row means stop.
- **The information barrier:** test agents never see `03-code/`. They get signatures rendered from the design model
  (`adapter.scaffold` output with no bodies). Only the FailureAnalyst reads code slices.
- **Graph order:** TEST runs after the P4 gate, as in the orchestration graph. Generating tests in parallel with P4 isn't needed,
  because the barrier already keeps the tests independent of the code. That saves one fork in the graph.
- **Artefact model:** `AcceptanceCriterion(given, when, then)` is the oracle source, test cases have `TST-NNN` IDs, the
  structural link is `TestCase.verifies`, and `trace.json` stays an export only. Agents emit `ModelPatch` ops
  (`collection="tests"` only).
- **Adapter:** consistency's `LanguageAdapter.run_tests(root, select) -> TestRun` and `deploy_template(model)`.
  Python uses `ast`, the second language is TypeScript with vitest.
- **UX:** a requirement × test grid with the failing test expandable (assertion → explanation → fix), a Deploy pane with
  the build log streamed, the C7 slot at 6:45–8:15 (mutation `>=`→`>` in the 24-hour cancellation check) and provenance badges (LIVE/REPLAY).
  Coverage and mutation score go in the report, and in the UI only if there's time.

## 2. Conflicts and resolutions (one each)

| # | Conflict | Resolution |
|---|---|---|
| R1 | **TestCase shape:** mine (`TC-`, oracle source, technique, status) vs the artefact model's (`TST-`, arrange/act/expected, `last_result`) | **The artefact model owns the class. I add 5 fields:** `technique` (ac / uc-flow / seq / transition / boundary), `oracle_ref: ID` (the AC, BR or CON it comes from), `oracle_quote: str` (validated as a substring of that element's text), `inputs/expected_values: dict`, and `smoke: bool`. `level` becomes `unit|integration|system|acceptance`, and smoke is a flag, not a level. "Planned/implemented" comes from `code_symbol` being set. The ID prefix is `TST`. |
| R2 | **Test marker:** consistency `@pytest.mark.trace("UC-03")` vs artefact `# trace: TST-007` | Use `@pytest.mark.trace("TST-007")`. It carries the **TST ID only**, and REQ/UC/SEQ are resolved through the graph, so if a requirement is re-mapped, no test file has to be edited. The vitest equivalent is `"[TST-007] …"` in the test name. |
| R3 | **Own mutator vs the adapter interface** | Mutation stays **outside** the required `LanguageAdapter` protocol. It is an optional `Mutator` protocol (`mutants(root, symbols) -> list[Mutant(FilePatch, op, symbol_id)]`), with a Python implementation of about 150 lines using `ast`. The core applies the `FilePatch`, calls `run_tests(select=…)` and reverts. TypeScript has no mutator, and the report says so. |
| R4 | **Sandbox:** orchestration wants a container with `--network none`, I said optional | **We decide on a container by default** for `run_tests`: same image as P6, `--network none`, 1 CPU, 1 GB, a *copy* of the workspace, no `OPENROUTER_API_KEY`. If Docker is missing, the fallback is a subprocess with a stripped environment, and the UI shows "not sandboxed". Both are behind a `Runner` that the adapter is built with, so the adapter itself doesn't know about Docker. |
| R5 | **Deployment drift vs the consistency area** | Consistency owns the `Finding`/drift report format and the UI. I provide a **deterministic two-way rule** `dep_files_match_model(model, 05-deploy)`: compose services ↔ NOD/ART, ports ↔ CPA, `depends_on` ↔ path direction. It emits `DEPLOY_*` findings into the same drift report. There is no three-way baseline for deploy files (cut). Deploy files carry `deploys` links so that impact analysis knows when a rebuild is needed. |
| R6 | **Showcases** (both proposals were close) | **Confirmed, with the details fixed.** *Small:* Task CLI (priorities, due dates, an overdue filter, JSON storage). CR: tags. *Medium (live demo):* room booking for HSG societies, built on FastAPI + SQLite + Jinja: no overlaps, max 3 h, admin confirms, Booking state machine. The P3 change adds "cancel ≥ 24 h before start", and that rule is the C7 mutant. *Large:* live departure board as **3 services linked by HTTP only (no Redis)**. `poller` (Python) polls transport.opendata.ch and POSTs to `api`. `api` (Python FastAPI) stores data, serves the board and POSTs delay events to `gateway`. `gateway` (**TypeScript**, Node, class-based `SubscriptionRegistry`, `DelayNotifier`, `WsServer`, vitest) pushes to browsers over WebSocket. In tests the external API is a recorded stub. CR: subscribing with a delay threshold, which touches all 3 services. |
| R7 | **SPEC_AMBIGUITY → P1** vs the orchestration graph | **No new edge.** The FailureAnalyst's `SPEC_AMBIGUITY` result becomes a pre-filled `ChangeRequest(kind="requirement", seed=[REQ/AC])`, shown at the fix gate. If the developer accepts it, it follows the existing route `change_request → compute_impact → ChangePlanner → dispatch`, which starts at REQ. That route is already allowed from any gate after P4. The test then runs again under the plan's TEST step. |

## 3. Scope reality check (2 students, ~4 weeks, about 40 % of one person)

**Minimal viable P5/P6 that still wins C7 and C1:** a test plan derived from ACs and UC flows, transitions enumerated
deterministically, pytest results per requirement, the FailureAnalyst with the 4 classes and one approved fix, curated demo mutants plus
`demo check`, a compose file from templates plus a smoke test, and a `run.sh` fallback.

| Week | Deliverable | Done when |
|---|---|---|
| **W1** (9–15 Nov) | Python `run_tests` with a Runner (subprocess), JUnit + marker parsing, `TestRun` → per-REQ status; compose/Dockerfile Jinja templates for one service | A hand-written test project gives pass/fail per REQ |
| **W2** (16–22 Nov) | `derive_test_plan` (AC, UC flows, SM transitions), TestDesigner prompt + `conftest` template, plan gate; `Deployer` + `verify_deploy` (build/up/smoke/down) + `run.sh` | Small showcase P5+P6 green end to end |
| **W3** (23–29 Nov) | FailureAnalyst (classification, patch proposal, SPEC_AMBIGUITY → CR); Docker Runner (`--network none`); Python mutator + `demo-mutants.json` + `env demo check`; `dep_files_match_model` | Medium showcase: inject → red → explained → fix → green, 5 times in a row |
| **W4** (30 Nov–6 Dec) | Large showcase: TS `run_tests` (vitest junit), 3-service compose; record the C7 cache; mutation scores per REQ for the report; rehearsals | Large is deployed or its failure is documented; `demo check` is green on the demo laptop |

**Cut order:** (1) the per-REQ mutation score (keep only the demo mutants), (2) the Docker runner (keep the stripped subprocess),
(3) boundary-value derivation (left to the LLM), (4) sequence-diagram call spies, (5) the third large service (merge poller into api).
**Never cut:** oracle refs on every TST, the per-REQ report, `demo check`, compose + smoke test, `run.sh`.

## 4. Final interface contract

| Interface | Owner | Signature / format | Used by |
|---|---|---|---|
| `TestCase` (model) | artefact model (+5 fields from R1) | `TST-NNN`; `verifies`, `level`, `technique`, `oracle_ref`, `oracle_quote`, `inputs`, `expected_values`, `smoke`, `code_symbol`, `last_result` | TestDesigner, UI grid, impact analysis |
| `derive_test_plan` | testing (deterministic) | `(model, scope: list[ID] \| None) -> list[TestCaseSkeleton]`: one per AC, UC flow, SEQ alt branch, SM transition and invalid (state, event) pair | TestDesigner (fills values), COV rule `cov_req_verified` |
| Test plan artefact | testing | rendered from `model.tests` to `04-tests/test-plan.md` (REQ × TST matrix, design coverage counts, not-automatable list) | plan gate, report |
| Test marker | testing | `@pytest.mark.trace("TST-007")` / vitest `"[TST-007] …"` | adapter parser |
| `LanguageAdapter.run_tests` | consistency (protocol), testing (implementations) | `(root, select: list[TST] \| None = None, coverage: bool = True) -> TestRun`, where `TestRun{cases: [CaseResult(node_id, tst_ids, outcome, duration, message, traceback)], coverage: {line, branch, per_file} \| None, runner: "container"\|"subprocess"}` | `run_tests` node, CR verify |
| `Runner` | testing | `exec(argv, workdir, timeout_s, network: bool) -> ExecResult`; implementations `DockerRunner` and `SubprocessRunner(env_whitelist)` | adapters, `verify_deploy` |
| `req_status` | testing | `(model, TestRun) -> dict[REQ, "pass"\|"fail"\|"partial"\|"untested"]`, using `verifies` + the trace graph | UI grid, `test-report.md` |
| `FailureAnalyst` output | testing (`AgentResult kind="fix_proposal"`) | `FailureAnalysis{tst_id, category: CODE_BUG\|TEST_BUG\|SPEC_AMBIGUITY\|ENV_OR_DRIFT, explanation, patch: FilePatch \| None, cr_draft: ChangeRequest \| None}` | fix gate, ChangePlanner |
| `Mutator` (optional) | testing | `mutants(root, symbols) -> list[Mutant]`; `04-tests/demo-mutants.json` `{id, patch, symbol_id, req, expected_failing: [TST]}` | demo button, `env demo check`, report |
| `deploy_template` | adapter | `(model) -> dict[path, content]` base Dockerfile/entrypoint per component language | Deployer |
| `render_deploy` | testing/deploy (Jinja) | `(model) -> dict[path, content]`: compose services from NOD+ART, networks/ports/env from CPA, `run.sh`/`stop.sh`; every file gets a `# trace: NOD-/ART-` header | Deployer |
| `verify_deploy` | testing/deploy | `(mode: "docker"\|"local") -> SmokeResult{build_ok, up_ok, cases: [CaseResult for smoke TSTs], logs_path}`, written to `05-deploy/smoke-report.md` | P6 gate, UI Deploy pane |
| `dep_files_match_model` | testing/deploy rule, consistency report | `(model, deploy_dir) -> list[Finding(kind=DEPLOY_*)]` | drift report, CR impact (rebuild?) |
