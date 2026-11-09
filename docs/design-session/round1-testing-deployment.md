# Design Session Round 1: Testing (P5) and Deployment (P6)

> **Role:** Testing & Deployment architect · **Status:** proposal for discussion · **Date:** 2026-11-09
> **Covers:** ENV-40..44, ENV-50..51, NFR-02, artefacts A16–A18, demo segments 7:30–9:00, Q10.
> **Binding inputs:** ADR 0003 (adapters, `run_tests`, `deploy_template`), 0004 (DeepSeek, daily budget),
> 0005 (LangGraph, interrupts), 0006 (Pydantic design model is the truth, stable IDs).

## 0. Core idea in three sentences

Tests are **designed from the requirements and the design model before the code exists**, by an agent
that is not allowed to see the code. Each expected value names its **oracle source**, i.e. the acceptance criterion
or constraint it comes from (lecture: the oracle problem). We then use **deterministic tools** (pytest,
coverage, our own small mutator, compose-file checks) to show that these tests actually catch bugs, and
we use the LLM only where judgement is needed: picking concrete values, writing test code, and explaining failures.

---

## 1. Test derivation

### 1.1 Sources and derivation rules

| Source (artefact) | Rule | Level | Deterministic or LLM |
|---|---|---|---|
| Requirement acceptance criteria (A3) | ≥ 1 test per criterion. P1 writes criteria as **Given/When/Then** (see assumptions), so each one maps to arrange/act/assert | acceptance | LLM fills concrete values |
| Use case main flow (A5) | 1 test per use case main flow | system | LLM |
| Use case alternative/exception flows (A5) | 1 test per alternative flow | system | LLM |
| Sequence diagram scenarios (A8) | 1 integration test per scenario; each `alt` branch is a separate case; asserts the observable outcome **and** that the participants named in the diagram were called, using spies on the interfaces from the design | integration | skeleton deterministic, values LLM |
| State machine (A10) | **Transition coverage**: 1 test per valid transition, plus 1 test per *(state, event)* pair that has no transition, which must be rejected. This is the `startBrewing()`/`BREWING` example from the lecture | unit | **enumerated deterministically** from the model, LLM writes bodies |
| Domain constraints (A3 constraints, A7 attribute constraints such as `0 < qty ≤ 99`, `duration ≤ 2h`) | **Boundary value analysis**: min−1, min, max, max+1, plus one equivalence class per enum value | unit | **deterministic** from the constraint (if it is machine-readable), else LLM |
| NFRs | Only if they can be measured (e.g. "responds < 500 ms" → smoke-level timing check); otherwise marked `not-automatable` in the plan, with a reason | system | LLM |

The deterministic parts are Python over the Pydantic model (ADR 0006). They cost no tokens and they make
coverage claims provable: "transition coverage of SM-Booking: 7/7 valid, 5/5 invalid" is a computed number,
not an LLM's opinion.

### 1.2 Data model (`TestCase`, part of the design model package)

```python
class TestLevel(str, Enum): UNIT="unit"; INTEGRATION="integration"; SYSTEM="system"; ACCEPTANCE="acceptance"
class Technique(str, Enum): ACCEPTANCE_CRITERION="ac"; UC_FLOW="uc-flow"; SEQ_SCENARIO="seq";
                            STATE_TRANSITION="transition"; BOUNDARY="boundary"; SMOKE="smoke"

class OracleSource(BaseModel):
    ref: str                     # e.g. "REQ-04/AC-2", "CON-03", "SM-Booking/T5"
    quote: str                   # the exact sentence the expected value is derived from
class TestCase(BaseModel):
    id: str                      # TC-017 (stable)
    title: str
    verifies: list[str]          # REQ-04, UC-02, SEQ-02/alt-1, SM-Booking/T5 ...
    level: TestLevel
    technique: Technique
    target: list[str]            # design elements exercised: CLS-BookingService.op-book, API-POST-/bookings
    preconditions: list[str]     # Given
    action: str                  # When
    inputs: dict[str, Any]
    expected: str                # Then (human readable)
    expected_values: dict[str, Any]
    oracle: OracleSource         # mandatory, so no expected value without a source
    status: Literal["planned","implemented","passing","failing","skipped","not-automatable"]
    smoke: bool = False          # reused by P6 as a deployment smoke test
```

Validation rules (hard, checked in code): every `verifies` ID exists, every `oracle.ref` exists, and
`oracle.quote` is a substring of that element's text. The last rule stops the LLM from inventing
expected values ("hallucinated oracle").

### 1.3 Test plan artefact (A16)

`04-tests/test-plan.json` (truth) plus a rendered `test-plan.md`:

1. Header: scope, levels used, pyramid counts (e.g. 18 unit / 6 integration / 5 system / 4 acceptance).
2. **Coverage matrix** REQ × TC: every functional REQ needs ≥ 1 TC, otherwise the critic flags it (ENV-23).
   Design coverage: every UC flow, every SEQ scenario/alt branch and every state transition is listed as covered or uncovered.
3. One table row per TC: ID · verifies · level · Given/When/Then · expected · oracle source.
4. "Not automated" section, each entry with a reason.

The developer approves the plan at an approval gate (`interrupt`) **before** test code is written. That is the
point where they can still say "this expected value is wrong", at almost no cost.

### 1.4 Keeping tests from mirroring the code

1. **Order:** the test plan, and if possible the test code, are produced right after P3 approval and in
   parallel with P4. The test agent runs before the code exists, which is test-first (FIRST: *Timely*).
2. **Context firewall (least privilege):** the Test Designer and Test Writer agents get these tools:
   `read_requirements`, `read_design_model`, `read_public_interface`. They have **no** read access to `03-code/`.
3. **Public interface stub:** `read_public_interface` returns signatures **rendered from the design class
   diagram (A7)** and the API endpoints from the component diagram (A11), not from the code. Code is
   generated from the same model (ENV-31), so the names match. If they don't, that is drift, and it shows up
   as an import error in a clean way.
4. **Black-box assertions only:** tests use public operations/endpoints, never private attributes. A lint
   step checks for `_private` access and `import` of non-public modules and rejects violations.
5. **Mutation check (§2.3)** proves empirically that the tests catch bugs. A test that mirrors the code would fail this check.

Agents: **Test Designer** (plan, mostly deterministic plus LLM for values) and **Test Writer** (pytest code from
the plan, one file per UC/feature). The two could be merged into one agent if the agent count gets too high.

---

## 2. Test execution

### 2.1 Through the LanguageAdapter

```python
class TestRunResult(BaseModel):
    cases: list[CaseResult]      # node_id, tc_ids, outcome, duration, message, traceback
    coverage: CoverageSummary | None   # line %, branch %, per-file, uncovered lines
    raw_report_path: str
def run_tests(self, project: Path, select: list[str] | None = None,
              coverage: bool = True, timeout_s: int = 120) -> TestRunResult
```

- **Python adapter:** `pytest -q --junitxml=report.xml --cov=<pkg> --cov-branch --cov-report=json`.
  Each test carries `@pytest.mark.tc("TC-017")`. A ~30-line conftest plugin writes the marker values
  into the JUnit `<properties>`, so the parser needs no LLM.
- **TypeScript adapter (if it's chosen in Q9b):** `vitest --reporter=junit` with the TC ID in the test name
  (`"[TC-017] rejects overlapping booking"`) and `--coverage` (v8, json-summary).
  **JUnit XML is the common format.** Java/JUnit produces it natively too.
- `select` allows targeted re-runs (only the TCs that verify the affected REQ). This is fast for the demo and for P7 regression.

### 2.2 Mapping results back to requirements

`TC → verifies` comes from the plan, and `trace.json` adds `REQ → UC → SEQ`. Rules:
REQ = **pass** if all its TCs pass, **fail** if any fails, **untested** if it has none, **partial** if some are skipped.
`test-report.md` (A17) shows the REQ table first (that is what the developer and the grader care about),
then failures with explanation, then coverage and mutation score. The UI shows a red/green badge on every
requirement and diagram element, which makes the C5 navigation stronger.

### 2.3 Coverage and mutation testing

- **Coverage:** pytest-cov is basically free, so we report line and branch coverage plus uncovered lines per design class.
  The lecture point we repeat in the report: *100 % coverage with weak oracles is false confidence*.
- **Mutation testing, decision:** we build **our own small AST mutator** (`env/testing/mutator.py`,
  roughly 150 lines with Python `ast`) with the lecture's operators: `NEGATE_CONDITIONALS`, `BOUNDARY`
  (`<`↔`<=`), `MATH` (`+`↔`-`), `FALSE_RETURNS`/`NULL_RETURNS`, `REMOVE_CALL` (drop a call that appears
  as a message in a sequence diagram).
  - It targets only functions with a `# trace:` link to a requirement, picks a sample of ≤ 30 mutants, and runs
    only the TCs that verify that requirement. This gives a **per-requirement mutation score**, which is a
    real differentiator and costs no LLM tokens.
  - Why not mutmut as the default: its runtime on medium projects, fragile config, and the fact that it doesn't know
    about our trace IDs. We can still run `mutmut run` once on the small showcase in the report as
    a cross-check (ENV-44 is a *Could*).
  - TypeScript: we use the same idea with a regex/tree-sitter mutator for 3 operators, or we skip it and say so.

---

## 3. Failure analysis loop (ENV-42)

```
run → failures? ─no→ report
        │yes
        ▼
  pre-classify (deterministic)
   ImportError/collection error/timeout → ENV_OR_DRIFT
   AssertionError                       → needs analysis
        ▼
  Failure Analyst (LLM)  input: TC (+oracle quote), REQ text, traceback,
                         code slice via code-map (only the target symbols)
        ▼
  classification + explanation + proposed patch
   CODE_BUG        → patch to 03-code
   TEST_BUG        → patch to test code (must still match the TC in the plan)
   SPEC_AMBIGUITY  → clarification question → route to P1
   ENV_OR_DRIFT    → show to developer / hand to consistency agent
        ▼
  interrupt: developer approves / edits / rejects
        ▼
  apply → targeted re-run → full re-run (regression)
```

Rules that keep this honest:

- The Analyst may read the code at this point. The firewall only applies to the *writing* of tests.
- **A test's expected value can never be weakened silently.** A `TEST_BUG` patch that changes an
  `expected_values` entry has to change the TC's `oracle` too, and the UI shows it as "test now
  disagrees with REQ-04/AC-2. Is the requirement wrong?". If the answer is yes, the case becomes `SPEC_AMBIGUITY`.
- `SPEC_AMBIGUITY` uses a LangGraph conditional edge back to the requirements agent. It produces a
  clarification entry (A2) and then a P7-style impact analysis, so the change goes through REQ → design → code → test.
  This is a **cross-phase loop that a linear pipeline cannot do**, which is a good C1/C4 argument.
- **Budget (NFR-06):** max 3 fix iterations per failing TC, max 10 Analyst calls per run, and the same
  failure signature twice in a row means stop. When the budget runs out, control goes back to the
  developer with the last analysis. Every iteration is logged in `RUN-LOG.md` and `failure-log.md`.
- Cost control: the Analyst gets one TC plus one code slice, never the whole project. Failures with the same root cause
  (same traceback frame) are grouped and analysed once.

---

## 4. The C7 demo: injected bug, red, explanation, fix, green

**Mechanism:** `env demo inject-bug [--mutant M-xx]` plus a UI button "Inject bug".

1. **Preparation (offline, days before):** run the mutator on the demo showcase and keep killed mutants
   that are *readable* and *requirement-relevant* (e.g. `BOUNDARY` on `duration <= 120` in
   `BookingService.book`, traced to REQ-04 "max 2 h"). Store 2–3 of them in
   `04-tests/demo-mutants.json`: patch, target symbol, the REQ, the TCs expected to fail.
2. **Inject:** apply the patch to the working tree (git-tracked, so it's reversible), and show the diff.
3. **Red:** targeted run of the TCs for REQ-04. The REQ badge turns red in the requirement view and the diagram.
4. **Explain:** the Failure Analyst output is classified `CODE_BUG`: "TC-021 (boundary max+1, oracle:
   REQ-04/AC-2 'bookings longer than 2 hours are rejected') expected rejection of 121 min; `book()`
   accepted it because the comparison is `<=` → `<` … patch: …".
5. **Fix:** the developer approves the proposed patch. The full suite re-runs, and the result is green.

**Making it reliable live:**
- The mutant is pre-verified as killed, so step 3 is deterministic. `env demo check` (run on demo
  morning) does inject → run → expect red → revert → expect green for every demo mutant, with no LLM calls.
- The Analyst call for that exact failure is **cached** (ADR 0004). We use temperature 0, and the cache key is the
  hash of the prompt. We say on stage that it is cached.
- **Safety net:** if the LLM patch doesn't turn the suite green, a "revert injection" button applies the
  inverse patch. We still get a red-then-green demo, and we say honestly that the LLM's fix failed.
- The demo is also more convincing with a second, **non-curated** step: show the per-REQ mutation table from §2.3
  ("REQ-04: 9/10 mutants killed; the survivor shows a missing test") and use it to answer Q&A.

---

## 5. Deployment (ENV-50/51, A18)

### 5.1 Generation from the deployment model: templates, not free LLM text

The deployment diagram (A12) is a Pydantic model, so generation is a **deterministic Jinja2 mapping**.
The LLM only fills structured gaps (start command, required env vars, health endpoint) as validated JSON.

| Deployment model element | Generated artefact |
|---|---|
| `Node` / `ExecutionEnvironment` (e.g. «container» python:3.12) | compose `service:` + `Dockerfile.<node>` (base image from the adapter's `deploy_template()`) |
| `Artifact` deployed on a node | `COPY`/build context and entrypoint of that service; one image per artifact-bearing node |
| `CommunicationPath` (protocol, port) | `ports:`/`expose:`, a shared `networks:` entry, env var `<TARGET>_URL=http://<service>:<port>` for the client service |
| `ExternalService` (e.g. transport API) | **not** a service. It becomes an env var for the base URL and a note in the README; in tests it's a stub |
| Database node / volume | `image: postgres:16` or a SQLite volume, `volumes:` |
| `DeploymentSpecification` | `.env.example`, healthcheck, restart policy |

Every generated file starts with `# trace: DEP-NODE-api, DEP-ART-api-image` (ADR 0006 Q5e), and
compose services carry `labels: {env.trace: DEP-NODE-api}`.

**Consistency check (deterministic, feeds P7 drift):** parse the compose YAML back and diff it against the
deployment model: services ↔ nodes, ports ↔ communication paths, `depends_on` ↔ path direction. Lakeside
rule 2 extended: every component in the component diagram is deployed on a node that has a service.
A manual edit of `docker-compose.yml` (e.g. a changed port) is detected as drift, the same way as in the code.

### 5.2 Verification

`env deploy verify`:
1. `docker compose build`, then `up -d`, then wait for the healthchecks (timeout 90 s).
2. **Smoke tests derived from use cases:** TCs with `smoke=True` (1–3 per showcase, from the most
   important UC main flow, e.g. "POST /bookings then GET /bookings contains it"), run as HTTP checks against
   the running stack from outside. These are the same TC IDs as in P5, so a smoke failure maps to a REQ.
3. `compose logs` are captured. Then `down -v`. The result goes into `05-deploy/smoke-report.md`.

For a CLI showcase: build the image, then `docker run app <command>`, then check stdout/exit code against the TC.

### 5.3 Fallback without Docker

The same model also renders `run.sh` / `run.ps1`: create a venv, `pip install -r requirements.txt`,
start one process per node with ports/URLs from the communication paths (env vars), and write the PIDs to a file. `stop.sh`
stops them. `deploy verify --mode local` runs the same smoke tests against `localhost`. The UI reports which
mode was used. Both artefacts are generated every time, so the demo machine without Docker still has a
working path. (The TypeScript service needs `node` installed; this is checked and reported up front.)

---

## 6. Sandboxing generated code (NFR-02)

The risk is real: generated code and tests run with our user's rights, and **`OPENROUTER_API_KEY` is in
the environment** (ADR 0004). A generated test that reads `os.environ` and logs it would leak the key.

| Option | Effort | Benefit |
|---|---|---|
| A. Subprocess runner: **stripped env** (whitelist PATH, HOME=tmp), cwd = showcase dir, timeout, output size cap | ~0.5 day | Stops the key leak and runaway loops. This covers most of the risk |
| B. Docker runner: `docker run --rm --network none --memory 1g --cpus 1 --read-only -v code:/app:ro --tmpfs /tmp` | ~1–1.5 days | Real least privilege, a good security slide (OWASP LLM05/LLM06). Slower (+2–5 s per run) |

**Proposal:** a `Sandbox` interface with A as the default (week 1–2) and B as an option behind a config flag (week 3).
The Docker image is the same one P6 builds, so the work is reused. The demo uses B if Docker is
available, otherwise A. Network-dependent tests (external API) never use the real network: they use recorded
fixtures (stub server / `respx`), which keeps them *Repeatable* (FIRST) and works with `--network none`.

---

## 7. Showcase proposals (Q10)

| | Small | Medium | Large |
|---|---|---|---|
| **Name** | *Task CLI*: to-do list with priorities, due dates, archive | *Study Room Booking (HSG)*: web app for booking group rooms | *Live Departure Board St. Gallen*: real-time public transport board with delay alerts |
| **Stack** | Python CLI, JSON file | FastAPI + SQLite/Postgres + server-rendered HTML | 3 services: Python *ingest* (polls the free transport.opendata.ch API, no key), **TypeScript** *realtime gateway* (WebSocket push), static web UI; Redis pub/sub or HTTP between them |
| **Why it's good for testing** | State machine OPEN→DONE→ARCHIVED (transition coverage), date boundaries | Rich business rules for boundaries and mutants: no overlap, max 2 h, cancel ≥ 1 h before, max 2 active bookings per student, booking state machine | Contract tests between services, an external-API stub (oracle from recorded data), a real-time scenario (delay > 3 min → alert within N s), and a test case for when the API is down |
| **Deployment** | Dockerfile + `run.sh` | compose: app + db, smoke test = book a room | compose with 3–4 services, networks, an external service in the diagram |
| **Maintenance change** | "add tags" (new REQ) | "rooms can be blocked for exams" (REQ + state) | "add a second station" or an API field rename (external change) |
| **Demo role** | live P1→P6 if time is short | **main live demo** (C7 mutant on "max 2 h") | in the repo + "what failed and why" slide |

The large showcase meets the brief's requirements for multi-service, external API, real-time and a second language, so the environment
will probably break somewhere, and the brief explicitly wants that documented. Fallback if it gets too big: drop
Redis and the separate UI service, so we have 2 services (Python ingest + TS gateway serving the UI).
*Option:* use the course's VeloCity or Lakeside case study as the medium showcase. The instructors know the
reference solution, which makes our quality commentary on the generated UML (C7) easy to check.

---

## 8. Differentiators, risks, scope cuts

**What goes beyond the typical student project**
- Oracle provenance: every expected value cites the requirement sentence, and this is checked mechanically.
- A context firewall: test agents can't read the code, and tests are written before the code.
- Computed design coverage (UC flows, sequence `alt` branches, state transitions) in addition to code coverage.
- A **per-requirement mutation score** without an LLM, built on the lecture's mutation operators.
- The failure loop can route back to **requirements** (SPEC_AMBIGUITY), not only to the code.
- Deployment artefacts are traced to the deployment diagram, and compose drift is detected like code drift.

**Risks**
| Risk | Mitigation |
|---|---|
| Interface stub and generated code disagree (names, signatures) and many tests fail on import | Code agent must use the same stub. A deterministic signature check (adapter `extract_structure` vs A7) runs *before* tests |
| LLM writes tests that don't run (fixtures, async, DB setup) | Per-showcase `conftest.py` **template** (DB reset, test client) from the adapter, not from the LLM. Collection errors trigger one automatic retry |
| Flaky real-time tests | Inject a clock/time source in the design. Use timeouts with tolerance. No real network |
| Daily budget during the fix loop | Iteration caps, grouping failures, caching |
| Docker missing or slow on the demo laptop | `run.sh` fallback, pre-built images, `demo check` |

**Scope cuts, in order, if we run short**
1. Docker sandbox (keep the stripped-env subprocess).
2. TypeScript mutator (Python only).
3. Sequence-diagram call spies (assert outcomes only).
4. LLM test-fix proposals for `TEST_BUG` (we only classify them and the developer edits).
5. Large showcase reduced to 2 services.
**Never cut:** test plan with oracle sources, per-REQ report, demo mutants with `demo check`, compose plus smoke test.

**Effort estimate (one person):** derivation + plan ~3 d, runner/report/plugin ~1.5 d, mutator ~1 d,
failure loop ~2 d, deployment templates + verify + fallback ~2.5 d, sandbox A ~0.5 d. About 10.5 days total, which
fits if one of us owns "after-code" (P5–P6) and also does the P7 test re-runs.

---

## 9. Assumptions about other areas

- **Requirements/artefact model:** acceptance criteria are stored as separate objects with IDs
  (`REQ-04/AC-2`) in Given/When/Then form. Constraints are machine-readable where possible
  (`{attr, op, value}`) so that boundary values can be derived deterministically. Use cases have structured
  main/alternative flows with step IDs.
- **Design model:** design class operations have typed signatures, and API endpoints are modelled in the component
  diagram (method, path, request/response schema). State machines exist as model objects with explicit
  `(state, event) → state` transitions and guards. The deployment model has `Node`, `ExecutionEnvironment`,
  `Artifact`, `CommunicationPath{protocol, port}`, `ExternalService`. Status enums = SM states (Lakeside rule 4).
- **Code agent:** generates code against the same public-interface stub, adds `# trace:` comments,
  and maintains the code-map (A15) that the Failure Analyst uses to get code slices.
- **Orchestration:** P5 test planning can run in parallel with P4 (a graph fork after P3 approval). The
  graph supports a conditional edge from the P5 failure loop back to P1, and there are interrupt gates for plan approval and
  fix approval. LLM calls go through `llm/` with a response cache.
- **Consistency/drift:** owns the generic model diff. P6 contributes a compose → deployment-model extractor,
  and P5 contributes the "tests reference a missing operation" signal.
- **UX/demo:** the UI shows REQ badges (pass/fail/untested), a test-plan table, a diff view for injected
  bugs and fixes, and buttons for *Run tests*, *Inject bug*, *Deploy & verify*.
