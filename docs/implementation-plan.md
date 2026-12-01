# Implementation Plan

> **Status:** v1, result of the design session on 2026-11-09 (5 specialist proposals, 5 cross-reviews,
> 1 grader red-team: [`design-session/`](design-session/)). New decisions are recorded as ADRs 0007–0011
> (*Accepted* by Torsten and Valeria on 2026-11-12). This file is the single plan we build from;
> when it changes, log why in `discussions/`.

## 0. The plan in one page

**What we build:** a LangGraph-orchestrated environment with **6 LLM agents** (several with real tool
loops behind an **MCP server**) on top of a **deterministic core**. The core holds the design model and
trace graph, renderers, consistency rules, drift detection, impact analysis, a test runner and deploy
templates. The developer works in a **FastAPI + HTMX** web UI with approval gates, clickable diagrams and
one-click requirement → diagram → code → test navigation.

**How we win** (in grader terms):

| Criterion | Our evidence |
|---|---|
| C1 | Phases are connected through IDs: the requirement's acceptance criteria give the test oracle, the design class diagram gives the code skeleton, and the deployment diagram gives the compose file. Shown live on room booking. |
| C2 | Three change kinds live in the demo: a design edit in PlantUML, a hand-edited code file → drift report → repair in both directions, and a requirement change request with an impact preview and **live** propagation. Two change requests take visibly different paths through the graph. |
| C3 | One workflow, a gate bar with diffs, an activity feed that says what each agent is doing, budget-aware error states. |
| C4 | 6 agents defined by role, context, tools and privilege; 3 loops plus 1 back-edge in the graph; an MCP server used by our agents (and by us during development); roster and graph diagram generated from code. |
| C5 | Trace focus: click REQ-004 and everything linked lights up (use case, class, sequence message, code lines, tests); click a code line to go back. |
| C6 | Three showcases, each with a maintenance change request committed, plus an honest small/medium/large table of tokens, failures and what broke. |
| C7 | Tests derived from acceptance criteria, written by an agent that cannot see the code. A bug is injected live → red → explained → fixed → green. Quality rubric per showcase, including a comparison of our generated design against a course reference solution. |

**Capacity reality:** 2 people × ~4 weeks next to other courses is about **20–25 focused person-days**.
All the proposals together were 60–80 days. The plan below is the cut version; §8 lists what we cut and
the order in which we cut further.

---

## 1. Settled decisions (resolving the conflicts between the proposals)

| Topic | Decision | Where |
|---|---|---|
| Change format | `ModelPatch{agent, phase, ops: list[ModelOp], summary}`; `ModelOp{op: add\|update\|remove\|rename\|link\|unlink, kind, id \| "$handle", fields, reason}`. One wire format. Consistency's `rename(...)`-style names are helper constructors. | `artefacts/ops.py` |
| IDs | `PREFIX-NNN`, assigned by code (`IdAllocator`), never by the LLM, never reused. New elements use temporary handles (`$c1`) that are resolved on apply. Prefixes: `REQ AC CLR UC ACT DOM CLS ATT OP ASC ENM SM SEQ MSG ACTV CMP NOD ART BR DEC TST CR`. Code symbols: `SYM-py:<qualname>`. | `artefacts/ids.py` |
| Source of truth | `model/model.json` (Pydantic). `trace.json`, the traceability matrix, `.puml`, `.svg` and `test-plan.md` are **generated**. | ADR 0006 |
| Impact analysis | **Consistency owns** `compute_impact(seeds, kind) -> ImpactSet` (deterministic graph walk). **Orchestration owns** `plan_change` + `dispatch` (ordering, gates). The LLM only maps change-request free text to seed IDs. | `consistency/impact.py`, `orchestrator/change.py` |
| Python parsing | Standard-library `ast` for Python. tree-sitter only for a second language. | ADR 0007 (amends 0003) |
| Tests | `TestCase` lives in the model (`TST-NNN`) with the testing fields (`verifies`, `level`, `technique`, `oracle_ref`, `oracle_quote`, `inputs`, `expected_values`, `smoke`). Marker `@pytest.mark.trace("TST-007")`. Tests are generated **after** the P4 gate, but the TestAgent only sees the *interface rendered from the design*, never `03-code/`. | `artefacts/model.py` |
| Baseline for drift | git tag `sync/NNN`, set only when drift is clean and tests are green. One commit per approved gate. | `consistency/baseline.py` |
| Consistency "agent" | **Not an agent.** Rules, drift and impact are deterministic modules; the LLM is used only where judgement is needed. | C4 argument |
| Business rules | `BusinessRule` (`BR-`) is a first-class element. Guards, transitions and self-messages reference it by ID, so Lakeside rule 1 is checked deterministically. | model |
| Demo showcase rules | Room booking: **REQ-004** "a booking lasts at most 2 h" (target of the injected bug); **BR-002** "cancellation only ≥ 24 h before start". Requirement CR: **CR-001** "rooms can be blocked for exams". | showcase |

---

## 2. Architecture

```mermaid
flowchart TB
    UI["Web UI (FastAPI + HTMX + SSE)<br/>stepper · gate bar · artefact tabs · trace focus · drift/impact panels"]
    subgraph ORCH["LangGraph orchestrator (deterministic phase state machine, SqliteSaver)"]
      P1[requirements_sg] --> G1{{gate}} --> P2[design_sg ⟲ critic loop] --> G2{{gate}} --> P4[code_sg] --> G4{{gate}} --> P5[test_sg ⟲ fix loop] --> G5{{gate}} --> P6[deploy_sg] --> G6{{gate}}
      CR[change request] --> IMP[compute_impact] --> PLAN[plan_change] --> DISP[dispatch → affected subgraphs only]
      P5 -. SPEC_AMBIGUITY .-> CR
    end
    subgraph AGENTS["6 LLM agents (AgentSpec registry)"]
      RA[RequirementsAgent] ; DA[DesignAgent] ; DC[DesignCritic] ; CA[CodeAgent] ; TA[TestAgent] ; FA[FailureAnalyst]
    end
    subgraph CORE["Deterministic core"]
      STORE[(ArtefactStore<br/>model.json + git)] ; TRACE[TraceGraph] ; REND[PlantUML renderers + class parser]
      RULES[consistency rules] ; DRIFT[drift detection + repair] ; ADP[LanguageAdapter: Python ast] ; RUN[test runner + deploy templates]
    end
    MCP["MCP server 'env-tools'<br/>read_element · query_trace · run_checks · run_tests · locate_symbol"]
    LLM["LLMClient: OpenRouter DeepSeek V4.1 Flash<br/>cache (live/record/replay/replay-strict) · token ledger · JSON repair"]
    UI <--> ORCH
    ORCH --> AGENTS
    AGENTS --> LLM
    AGENTS -- tool calls --> MCP --> CORE
    ORCH --> CORE
```

### 2.1 Agent roster (ADR 0008)

| Agent | Responsibility | Reads | Output | Tools (MCP) | Loop / cap | Week |
|---|---|---|---|---|---|---|
| **RequirementsAgent** | Description → requirements with acceptance criteria; **asks clarifying questions** instead of guessing; explain mode | description, clarifications | `ModelPatch` (REQ/AC/BR/glossary) + questions | `read_element` | ≤ 2 question rounds | W1 |
| **DesignAgent** | Requirements → all design views; revise from comments; "why / alternative" (explain mode); semantic fill for design ← code repair | requirement slice, findings | `ModelPatch` | `read_element`, `query_trace`, `run_checks` | **tool loop**: generate → run_checks → fix, ≤ 3 iterations | W2 |
| **DesignCritic** | Semantic review the rules can't do (responsibility placement, missing concepts, GRASP/SOLID smells) | model + rule findings, *not* the designer's reasoning | findings | `read_element`, `query_trace` | 2 critic rounds | W2 |
| **CodeAgent** | Fill method bodies into the deterministic skeleton, one class per call; code ← design repair bodies | design class + sequences of that class | `FilePatch` per symbol | `read_element`, `locate_symbol` | ≤ 2 repairs per class | W2 |
| **TestAgent** | Fill test values from acceptance criteria / flows / transitions; write pytest code. **Firewall: never sees `03-code/`**, only the interface rendered from the design | requirements, ACs, design interface | `TestCase` ops + test files | `read_element`, `query_trace` | 1 call per test group | W3 |
| **FailureAnalyst** | Classify failures (`CODE_BUG / TEST_BUG / SPEC_AMBIGUITY / ENV_OR_DRIFT`), explain, propose a fix or a change request. **Opposite privilege:** reads code and tracebacks, only *proposes* | failing test, traceback, code, oracle | `FailureAnalysis` | `read_element`, `locate_symbol`, `run_tests(select)` | **tool loop**, 3 per test, 10 per run | W3 |

**LLM-assisted functions** (single call, no loop): `classify_intent` (free-text chat), `change_seeds`
(change request → seed IDs), `deploy_fill`, `drift_match` (ambiguous renames).
**Deterministic nodes:** `render_views`, `check_consistency`, `scaffold_code`, `detect_drift`,
`compute_impact`, `plan_change`, `dispatch`, `run_tests`, `deploy_verify`, `commit_step`, `gate`.

**C4 argument (why not one agent):**
- **Context isolation.** Each agent gets only the slice it needs, which keeps calls small for the budget. We measure this once: split vs. single agent.
- **Test-oracle firewall.** The TestAgent never sees the code, so expected values come from the requirements.
- **Opposite privileges.** The TestAgent writes tests without seeing code; the FailureAnalyst reads code but only proposes.
- **Independent critic.** The DesignCritic sees rule findings, not the designer's reasoning. Independence comes from the information barrier and the deterministic rules, not from a second model.
- **Addressable units.** A change request re-runs only the affected agents.

**Where the LLM decides control flow** (the answer to "fixed script?"):
- The FailureAnalyst's classification routes to the code fix, the test fix, or back to P1.
- `change_seeds` + impact skips untouched layers.
- Inside the tool loops, agents choose which tools to call and when to stop.
- The phase order itself is fixed by design (developer control), and we say so.

### 2.2 Data model (artefact area)

`ProjectModel` contains:
- **Requirements:** `Requirement` (FR/NFR) with `AcceptanceCriterion` (Given/When/Then); `Clarification`; `BusinessRule`; `GlossaryTerm`.
- **Use cases:** `Actor`; `UseCase` (main and alternative flows).
- **Classes:** `DomainConcept` (analysis level); `DesignClass` (attributes, operations, visibility, types); `Association`; `Enumeration`.
- **Behaviour:** `StateMachine`; `SequenceDiagram` with `Message` that references an `OP-` and an optional `alt` fragment; `Activity` (medium and large only).
- **Architecture:** `Component`; `Node` / `Artifact` (deployment, with image, ports, env, health check).
- **Other:** `DesignDecision`; `TestCase`; `ChangeRequest`; `AcceptedDeviation`.
- **Every element:** `id, status (draft|approved|suspect), provenance (LIVE|REPLAY|EDITED), trace links`.

Trace link types: `refines, realises, implements, verifies, deploys, derives` (some implied by fields, rebuilt by `TraceGraph.build`).

**Schema v0 by Fri 13 Nov, freeze Fri 20 Nov.**

### 2.3 Consistency, drift, change propagation

**Rules** (`consistency/rules.py`, deterministic):
- Lakeside L1 (via `BR-` references), L2, L4, L5.
- Coverage: each FR has a use case, each use case has a sequence diagram (medium/large), each class traces to a requirement or is marked technical.
- Notation: naming, labelled branches, multiplicities.
- Smells: God class, cyclic dependencies.
- L3 ("contradicts a constraint") goes to the DesignCritic.

**Drift detection** (`detect_drift`):
1. Python `ast` extracts the code into `CodeStructure`.
2. Code symbols are matched to design elements: first by `# trace:` comment, then by name, then by signature similarity. The LLM (`drift_match`) is used only for ambiguous cases.
3. A **two-way diff** (design vs. code) is enriched by the `sync/` baseline to decide which side changed. That gives the suggested direction; the developer is only asked when both sides changed.
4. Fingerprints protect hand-edited symbols from being overwritten.

**Repair:**
- Design ← code: deterministic `ModelPatch` from the extracted structure. The DesignAgent fills only semantics (e.g. multiplicities).
- Code ← design: deterministic skeleton patch per symbol. The CodeAgent writes only method bodies.
- The developer chooses the direction per finding. Ignored findings become `AcceptedDeviation`.

**Change requests:**
- Three kinds: `requirement | design | code | bug`.
- `change_seeds` → `compute_impact` → impact preview ("1 REQ, 1 UC, 3 design elements, 4 symbols, 3 tests; 37 untouched") → `plan_change` → `dispatch` per layer with a gate each → `verify` (drift clean + tests green) → `mark_sync`.
- A **bug report** goes straight to code + tests. That is the second, visibly different path through the graph.

### 2.4 Testing & deployment

- `derive_test_plan` (deterministic) produces test skeletons: one per acceptance criterion, use case flow, sequence `alt` branch, state transition and invalid (state, event) pair. The TestAgent fills in inputs and expected values, each citing its oracle (`oracle_ref` + `oracle_quote`). The test plan gate comes before any test code is written.
- `run_tests` (adapter) runs pytest with JUnit XML and coverage. `req_status` gives pass/fail/partial/untested per requirement.
- **Sandbox:** generated code runs in a `SubprocessRunner` with a stripped environment (no API key), confined to the working directory, with timeouts. A Docker runner is optional. Docker is used for P6.
- **C7 bug demo:** curated mutants in `04-tests/demo-mutants.json`, plus Inject / Explain / Apply fix / Revert. `env demo check` has to pass red→green 5 times in a row. For the report, `mutmut` runs once on non-curated mutants to give an honest mutation score.
- **Deploy:** Jinja templates produce the Dockerfile, compose file and `run.sh`, with `# trace: NOD-/ART-` headers. The LLM only fills gaps (`deploy_fill`). `verify_deploy` builds, starts and runs smoke tests derived from use cases. `dep_files_match_model` reports deploy drift into the drift report.

### 2.5 LLM layer & budget (ADR 0009)

- `LLMClient.call(agent, template, slices, schema)` talks to OpenRouter at temperature 0.
- **Cache:** SQLite, keyed on `sha256(model, agent, template_v, schema_v, canonical_messages)`.
- **Modes:** `live | record | replay | replay-strict`. In `replay-strict` a cache miss is an error, so we never pass off a live call as a replay.
- **Token ledger** per agent and phase. Its output goes straight into the small/medium/large table.
- **JSON repair:** on a validation error, one cheap call that gets only the bad output, the errors and the schema (max 2).
- **Budget exhausted:** `BudgetExhausted` stops the run at a gate with `reason=budget_exhausted`. The state is checkpointed and the run resumes the next day. Everything deterministic keeps working.

### 2.6 MCP server (closes the "no MCP" gap)

`env-tools` (Python MCP SDK) exposes the core read-only, plus `run_checks` and `run_tests(select)`:
`read_element(id)`, `query_trace(id, dir)`, `run_checks(scope)`, `run_tests(select)`, `locate_symbol(id)`.

- Our agents use it through LangChain's MCP adapters. Tool sets are per agent, following least privilege.
- We use the same server from Codex/Claude Code while developing (dogfooding). This is report material.
- Cost: about 1 day. It answers the brief's explicit MCP suggestion and makes the tool loops real.

### 2.7 UI (ADR 0010)

FastAPI + Jinja + HTMX + SSE (`graph.astream`). Every state change goes through `POST /runs/{id}/resume`.

Minimal panel set:
- stepper + gate bar
- activity feed with budget meter
- requirements table (with markdown editor)
- diagram tabs (4+1) with clickable SVG (`[[#ID]]` links) and a side panel (trace, Why?, "suggest alternative")
- one diff dialog (patch viewer with one checkbox per op)
- code viewer with trace gutter
- test grid (Inject / Explain / Apply / Revert)
- drift panel and impact panel
- provenance badges
- stage reset for the demo

Two small JS pieces: CodeMirror (PlantUML/code editor; textarea fallback) and `trace.js` (~80 lines, highlighting).

The endpoint and event contract is in [round2-ux-demo §5](design-session/round2-ux-demo.md).

---

## 3. Repository layout

```
src/env/
  orchestrator/   graph.py (StateGraph + subgraphs), state.py (EnvState), gates.py, change.py (plan_change, dispatch)
  agents/         registry.py (AgentSpec), requirements.py, design.py, critic.py, code.py, test.py, failure.py, prompts/*.md
  llm/            client.py (OpenRouter, cache, modes, ledger, JSON repair)
  artefacts/      model.py, ops.py, ids.py, store.py, trace.py, validate.py
  render/         plantuml/*.py (8 views), svg.py (local jar + hash cache), parse/class_parser.py, parse/requirements_md.py
  consistency/    rules.py, drift.py, repair.py, impact.py, baseline.py
  adapters/       base.py (LanguageAdapter, CodeStructure), python/ (ast extraction, scaffold, patching, pytest), llm_fallback/
  testing/        derive.py, runner.py, results.py, mutants.py
  deploy/         templates/*.j2, render.py, verify.py
  mcp/            server.py (env-tools)
  ui/             app.py (FastAPI), templates/, static/ (htmx, trace.js, codemirror)
  cli.py          env run | demo check | demo reset | metrics
tests/            unit tests of the environment itself (renderers, ops/apply/undo, ids, trace, rules, drift benchmark, runner)
showcases/        small-task-cli/, medium-room-booking/, large-departure-board/ — each its own git repo of generated artefacts
```

---

## 4. Showcases (ADR 0011)

| | Small | Medium (live demo) | Large (stress test) |
|---|---|---|---|
| Project | **Task CLI**: to-do list with priorities and due dates | **HSG room booking**: web app (FastAPI + SQLite + simple HTML), booking state machine, REQ-004 (max 2 h), BR-002 (cancel ≥ 24 h) | **St. Gallen departure board**: polls the public Swiss transport API, a backend service + a live board pushed to the browser via SSE |
| Stresses | baseline, speed | state machine, business rules across views, persistence, web front end | multiple services, external API, real-time, non-trivial design |
| Maintenance change | **bug report** (due-date sorting) → code + tests path | **CR-001** exam blocking (requirement → all layers) + live code drift | requirement change (add a favourite stop) + documented failures |
| Second language | — | — | **Live-board frontend in TypeScript** via the LLM-fallback adapter (lower confidence, shown honestly); tree-sitter TS adapter is a W4 stretch |
| Deliverables | all A1–A22 artefacts | all, the demo | all that worked + failure table |

**Quality benchmark (C7, report):** run the **VeloCity case description** through P1–P3 and compare the
generated use case/class/activity diagrams with the course's reference solution (defect count per
diagram type). Cheap (no code), and it gives *measured* design quality.

---

## 5. Week plan

Owners are a proposal (Q1b): **Torsten** = orchestration, LLM layer, agents P1–P3, MCP, UI. **Valeria** =
artefact model, renderers, adapter + drift + impact, testing + deploy. Both: showcases, demo, report notes.
This split also makes the two report reflections genuinely different.

### W1 · 9–15 Nov: spikes + walking skeleton

| Task | Owner | Done when |
|---|---|---|
| **Spike A:** LangGraph interrupt + SqliteSaver + resume through FastAPI/HTMX/SSE | T | Approve button resumes a graph; restart the server, resume works |
| **Spike B:** DeepSeek JSON patches: 20 sample patch requests against the schema | T | First-try validity rate and token cost measured → decides patch granularity |
| **Spike C:** PlantUML `[[#ID]]` links on class *and* sequence messages in SVG | V | Go/no-go for clicking sequence messages |
| `LLMClient` (cache, modes, ledger, JSON repair) | T | Unit tests; replay of a recorded call needs no network |
| Schema v0 (`model.py`, `ops.py`, `ids.py`, `store.py` with preview/apply/undo/commit) | V | Unit tests incl. undo and `$handle` resolution |
| RequirementsAgent + P1 gate in the UI (questions → answers → requirements table → approve) | T | Small showcase P1 works end to end |
| Renderers: use case + class | V | Golden-file tests |
| Ask Luca: Ollama fallback (Q13), deadlines (Q12) | T | Answer logged |

### W2 · 16–22 Nov: design phase + code skeleton

| Task | Owner | Done when |
|---|---|---|
| DesignAgent (tool loop) + DesignCritic + `check_consistency` rules | T + V | Small and medium P2/P3 produce all views; rules report findings |
| Remaining renderers (sequence, state, activity, component, deployment, domain) + `to_svg` cache | V | Golden-file tests |
| Diagram tabs, side panel (Why?, alternative), diff dialog, provenance badges | T | Design change via chat updates all views |
| Class-diagram PlantUML parser → `ModelPatch` | V | Rename an operation in PlantUML → diff → all views update |
| Python adapter: `extract_structure`, `scaffold` (skeleton with `# trace:`), `replace_symbol` | V | Skeleton from design passes `detect_drift` = 0 |
| CodeAgent (bodies per class) | T | Small showcase runs |
| MCP server `env-tools` + wiring into DesignAgent | T | Agent tool calls visible in the activity feed |
| **Schema freeze Fri 20 Nov** | V | — |

### W3 · 23–29 Nov (no lecture 24 Nov): wings after code

| Task | Owner | Done when |
|---|---|---|
| `derive_test_plan`, TestAgent, `run_tests`, `req_status`, test grid | V | Small + medium: tests per requirement green |
| FailureAnalyst (tool loop) + fix gate + SPEC_AMBIGUITY → CR | T | Injected bug → explanation → fix → green |
| Demo mutants + `env demo check` | V | 5× red→green in a row |
| Deploy templates + `verify_deploy` + deploy drift | V | Medium: `docker compose up` + smoke tests green; `run.sh` fallback |
| `detect_drift` + repair both ways + drift panel | V + T | Hand-edit benchmark (≥ 15 seeded edits as pytest cases) passes |
| `compute_impact`, `plan_change`, `dispatch`, impact panel, bug-report path | T + V | CR-001 propagates on medium; bug report takes the short path |
| Trace focus (C5) + code gutter | T | REQ-004 → … → test and back in ≤ 6 clicks |
| **Small showcase complete** incl. its maintenance change | both | All artefacts in `showcases/small-task-cli/` |

### W4 · 30 Nov – 6 Dec (no lecture 1 Dec): showcases + demo

| Task | Owner | Done when |
|---|---|---|
| Medium showcase complete (CR-001 + drift) | both | Artefacts committed |
| Large showcase run, failure table | both | Whatever worked is committed, plus `FAILURES.md` with numbers |
| LLM-fallback adapter for TS (stretch: tree-sitter adapter) | V | TS frontend extracted with "low confidence" badge |
| VeloCity quality benchmark | T | Defect table per diagram type |
| Metrics export (small/medium/large table), architecture slide generated from registry + graph | T | Slide + table ready |
| UI freeze **3 Dec**; two timed rehearsals; recorded fallback video in chapters | both | ≤ 11:30 twice |

After the demo: buffer until 14 Dec if we get the later slot; code submission 16 Dec; reports by 30 Dec.

#### W4 status (1 Dec): what is still open from W2/W3, and the order we close it

ADR 0014–0017 took W3 further than planned (review queue, tickets, change sets), but four planned items were never
built. They come first because they are graded (C4, C7, P3) and the rest of W4 depends on them
([discussion](discussions/2026-12-01-w4-plan.md)):

| # | Task (planned in) | Owner | Done when |
|---|---|---|---|
| 0 | ADR 0014–0017 accepted; *check* instead of *verify*; README status + known limits | T | ✓ PR #17 |
| 1 | MCP server `env-tools` + tool loops (W2, ADR 0008): read-only tools over our own functions, permissions from `registry.py` (all 5 agents listed), round cap, self-check round for design and code | T | ✓ PR #18 (tools, loop, registry) + #19 (agents over MCP, `env mcp`); self-check round still open |
| 2 | DesignCritic in P3 (W2): findings from rules first, then the LLM; ticked findings are applied as a design change set (ADR 0017) | T | ✓ PR #20 (ADR 0020): P3 gate, apply as change set, rounds, live run |
| 3 | Test strength per requirement (W3 "demo mutants"): seeded faults in the code each requirement traces to, run that requirement's tests | T | ✓ ADR 0022: P5 card shows "n of m seeded faults caught" and the survivors; no LLM call |
| 4 | Cost per phase and per ticket (ADR 0009 budget) | T | ✓ ADR 0021: phase bar, ticket banner and P7 list show tokens and USD; replayed calls count at their recorded cost and say *replayed* |
| 5 | Undo a change set through the gate commits (new commit, no rewrite) | T | ✓ ADR 0023: `Ticket:` trailer on every commit; "Undo CR-…" on closed tickets restores model and files, re-checks the deployment; refused if later work is on top |
| 6 | Criteria evidence generated by `trace_report.py` (C1–C7 → ENV → tests → last result) | T | ✓ `docs/criteria-evidence.md` (generated, `--check` in CI); each CI run's results per criterion in the job summary |
| 7 | Showcases re-run, demo cache recorded, rehearsals, slides | both | as in the table above |

---

## 6. Demo script (12 min, medium showcase)

Based on [round2-ux-demo §3](design-session/round2-ux-demo.md), with the grader's honesty fix: **the
requirement change propagation runs LIVE**. If it runs over time in rehearsal, it runs live on the small
showcase instead. Replay is acceptable only for initial design generation and code bodies, and we say so.

| Time | Segment | Mode |
|---|---|---|
| 0:00–1:30 | Hook + architecture slide (generated roster + graph, MCP) | — |
| 1:30–2:50 | **P1** paste description → 3 clarifying questions → answers → requirements → approve | LIVE |
| 2:50–4:20 | **P2/P3** 4+1 tabs, "Why?" on `Booking`, **design change: rename operation in PlantUML** → class + sequence update, critic finding → fix | design generation REPLAY (said); edit LIVE |
| 4:20–5:30 | **C5** REQ-004 → UC → class/op → sequence message → code line → test, and back | deterministic |
| 5:30–7:00 | **P5/C7** tests green per requirement → inject bug → REQ-004 red everywhere → explain → fix → green | pytest real; explanation LIVE (cached fallback) |
| 7:00–7:20 | **P6** smoke report + open the app | cut second |
| 7:20–9:00 | **P7a requirement change** CR-001 → impact preview → propagation with gates → "patched x of y lines, 0 hand edits overwritten" → tests green | **LIVE** |
| 9:00–10:00 | **P7b code change** hand-edited file → drift report → 2× design ← code, 1× code ← design → drift clean | LIVE |
| 10:00–11:00 | small/medium/large table + what broke on the large showcase | slide |
| 11:00–11:30 | close; 30 s buffer | — |

Cut order if late: P6 → architecture slide to 40 s → P7a shows impact preview + replay of propagation (announced).
The three C2 change kinds are labelled as such on screen.

---

## 7. Quality & evidence (report material collected continuously)

- **Environment tests in CI:** renderers (golden files), ops apply/undo, ID allocation, trace graph, rules, drift benchmark, runner. Graders will ask.
- **Per-showcase quality rubric** (`showcases/*/QUALITY.md`): requirement precision, UML correctness against the notation rules, code-follows-design (drift = 0 after generation), tests that catch mutants, deployment runs.
- **Metrics per run:** tokens per agent/phase, validation retries, # clarifying questions, critic findings (true/false), drift findings, test pass rate, mutation score, wall time.
- **"Where it fails" list per area:** drift (behavioural changes without structural change go undetected; only tests catch them), renames with signature change, flash-model design quality, the large showcase.
- `report-notes/ai-tool-log.md` and `failure-log.md`, updated per session (AGENTS.md routine).

---

## 8. What we cut (and the order to cut further)

**Cut already, versus the proposals:** 11 → 6 agents; own mutation tool (curated mutants + one `mutmut` run instead); Docker test sandbox (stripped subprocess instead); router agent, budget guard and parallel fan-out; three-way rename scoring and "moved" detection; runtime conformance checking; PlantUML parsers for sequence and use case diagrams (LLM translation path instead); CodeMirror extras, side-by-side alternatives, snapshot button.

**Cut further, in this order, if we fall behind:**
1. TS tree-sitter adapter (keep the LLM-fallback path)
2. DesignCritic LLM part → rules only
3. Activity + state renderers for the small showcase
4. P6 segment in the demo
5. Live P7a on medium → live on small

**Never cut:** gates + diff dialog; IDs + renderers; trace navigation; skeleton-then-bodies code generation; tests from acceptance criteria with the firewall; drift detection and repair in both directions; impact preview; replay cache + ledger; one maintenance change per showcase.

---

## 9. Open decisions for Torsten & Valeria

1. **Work split** as proposed in §5? (Q1b)
2. **Large showcase with TypeScript via the LLM-fallback adapter.** The grader advised all-Python to save time; we keep TS because multi-language is a goal. OK?
3. **Live P7a requirement change** on medium (risk: time and budget on demo day) vs. on small.
4. Questions for Luca on 10 Nov: Ollama fallback allowed? Deadlines (13/16 Dec, 18/30 Dec)?
   *2026-11-12: Ollama dropped — we use the lab's OpenRouter key only (Q13 resolved, NFR-03 v0.2).*
