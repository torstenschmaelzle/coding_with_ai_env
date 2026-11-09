# Design session, round 1: Agent roster and orchestration

> **Status:** proposal (round 1), not yet an ADR. **Author role:** orchestration & agent architect.
> **Binding constraints:** ADR 0003 (language adapters), 0004 (DeepSeek V4.1 Flash only, daily budget), 0005 (LangGraph, explicit graph, interrupts, SQLite checkpointer), 0006 (Pydantic design model is the source of truth, canonical PlantUML).
> **Decides / proposes:** Q8 (code generation), the agent roster, graph, state and budget layer. Candidate ADRs: 0007 orchestration graph, 0008 Q8 code generation, 0009 LLM budget layer.

## 0. Core idea in three sentences

The **orchestrator is deterministic code**: a LangGraph phase state machine with approval gates. It does not use an LLM manager, which saves budget and makes the graph explainable. The **agents are LLM nodes with narrow contexts, typed outputs and least-privilege tools**. They never write files directly. Instead they return **patches (`ModelOp` lists) against the typed artefact model**, which the store validates, applies, versions and shows to the developer as a diff at the next gate. **Dynamic behaviour** sits where the assignment needs it: critic loops, test→fix→rerun loops, and P7 change requests routed only to the agents the trace graph marks as affected.

## 1. Agent roster

### 1.1 Why multi-agent, given that "often a single agent is sufficient"?

We will be asked this, so here is the answer. With **one model** (ADR 0004), splitting into agents has to buy something other than model diversity. It buys five things:

1. **Context isolation = budget.** A single agent with tools accumulates the whole project in its conversation, and every turn re-pays for it. Our agents each get a *slice* built by a `ContextBuilder`. For example, the code agent sees one class plus its neighbours' signatures, not the requirements prose. Under a daily token limit this is the biggest lever we have.
2. **Information barriers for quality (C7).** The *TestDesigner* deliberately gets requirements, use cases, sequences and **public signatures only, no method bodies**. That is the oracle problem from the testing lecture: expected values must come from the requirements, not from the code. A single agent cannot "un-see" the code it just wrote.
3. **An independent critic (P3).** Self-review in the same context tends to confirm itself. The `DesignCritic` has a different rubric (Lakeside rules, coverage, GRASP smells) and never sees the designer's reasoning, only the model.
4. **Least privilege (security lecture, NFR-02).** Tool sets differ per role. The test agent cannot edit code, the code agent cannot run Docker, and nobody gets a shell. In a single agent every tool is available at all times, which is OWASP LLM06 (Excessive Agency).
5. **Addressable units for change propagation (C2, P7).** A requirement change must re-run *only* the design patch → affected classes → affected tests. That needs agents as separately invocable nodes with declared `reads`/`writes`, so the router can compute *who* is affected.

We also say where we did **not** split: deployment is one agent, mostly template plus LLM fill. Rendering, consistency rules and drift diffing are **plain Python, not agents**: "use automation where rules suffice" (lecture slide "When to build an agent").

### 1.2 Roster

Every agent is declared once as an `AgentSpec(name, purpose, reads, writes, tools, prompt_file, output_schema, budget, stop)` in `src/env/agents/registry.py`. The docs table and the C4 slide are **generated from the registry** (see §7).

| Agent (module) | Single responsibility | Reads (slice) | Writes (via store) | Tools | Stop / budget |
|---|---|---|---|---|---|
| `Router` (`agents/router.py`) | Classify a free-text developer message into an intent | message, current phase, artefact ID index (names only) | — (returns `Intent`) | none | 1 call; buttons bypass it |
| `Elicitor` (`agents/requirements.py`) | Find gaps and ask clarifying questions; draft requirements from answers | A1, A2, glossary | A2, A3, A4 as `ModelOp`s | none | ≤ 2 question rounds × ≤ 5 questions; stops when its `open_issues` list is empty or the developer says "assume defaults" |
| `Architect` (`agents/design.py`) | Turn approved REQs into design model ops, one view group per call | REQ model (IDs, titles, criteria), current design model (compact) | A5–A13 as ops | none (rendering is deterministic) | 1 call per view group (scenarios / logical / process / dev+physical); ≤ 2 revise rounds |
| `DesignCritic` (`agents/critic.py`) | Find what the Python rules can't: unclear responsibilities, God class, missing unhappy paths | design model, REQ IDs, **deterministic findings** from `consistency.check()` | A14 findings | none | 1 call per round; the loop ends when there are no `blocker` findings or after 2 rounds |
| `Explainer` (`agents/explain.py`) | Answer "why?" / "what are alternatives?" at any gate; **read-only** | element by ID + its trace neighbourhood + A13 | — (chat only) | `read_artefact(id)` | 1 call per question; no state change |
| `Coder` (`agents/code.py`) | Fill method bodies of a deterministically generated skeleton, one class per call | design class + sequences it participates in + neighbour signatures | `03-code/**` via adapter | `adapter.scaffold`, `write_code(path ∈ 03-code)` | 1 call per class (+1 repair if it fails to parse); fan-out via `Send` |
| `TestDesigner` (`agents/test_design.py`) | Derive test plan + test code from REQs/UCs/sequences | REQ criteria, UCs, sequences, **public signatures only** | A16, `04-tests/**` | `write_test(path ∈ 04-tests)` | 1 call per UC; no code bodies in context |
| `FailureAnalyst` (`agents/test_fix.py`) | Explain a failure and decide *code bug vs. wrong test vs. ambiguous requirement*; propose a patch | failing test, trimmed trace, the code symbol under test, linked REQ | patch proposal (not applied) | `run_tests` (sandbox, read-only result) | ≤ 3 fix→rerun iterations, then hand back |
| `Deployer` (`agents/deploy.py`) | Fill the adapter's deploy template from the deployment/component model; build + smoke test | A11, A12, entry points | `05-deploy/**` | `docker_build`, `compose_up_smoke` (fixed commands, timeouts) | ≤ 2 build attempts |
| `ChangePlanner` (`agents/change.py`) | Classify a CR (req / design / code / bug), confirm the impact set, order the steps | CR text, `TraceGraph.impacted(seed_ids)` (deterministic), touched element summaries | A19 `ChangePlan` | `trace_query` | 1 call (+1 after developer edits the plan) |
| `DriftRepairer` (`agents/drift.py`) | Explain a deterministic drift diff and propose repair ops in the chosen direction | `DriftReport` (from adapter diff), affected elements | A20; ops for the design **or** code side | none | 1 call per drift cluster |

Deterministic (non-LLM) nodes: `render_views`, `check_consistency`, `scaffold_code`, `run_tests`, `detect_drift`, `compute_impact`, `commit_snapshot`, `gate`.

## 2. LangGraph graph

Top level: `EnvGraph = StateGraph(EnvState)`, compiled with `SqliteSaver("showcases/<name>/.env/checkpoints.sqlite")`, `thread_id = "<showcase>:<run>"`. The phases are **compiled subgraphs** used as nodes. Every gate is the same function `gate(phase)` that calls `interrupt(GateRequest)` and returns `Command(goto=…)` based on the resolved intent.

```mermaid
flowchart TB
    START((start)) --> intake[intake<br/>store A1]
    intake --> REQ

    subgraph REQ[requirements_sg]
        el[Elicitor: find gaps] -->|questions| qgate{{interrupt: answer questions}}
        qgate --> el
        el -->|no open issues| rdraft[Elicitor: draft REQ ops] --> rval[validate + apply]
    end
    REQ --> G1{{gate P1}}

    subgraph DES[design_sg]
        arch[Architect: ops per view group] --> rend[render_views] --> chk[check_consistency<br/>deterministic]
        chk --> crit[DesignCritic]
        crit -->|blockers and round<2| arch
    end
    G1 -->|approve| DES
    DES --> G2{{gate P2/P3}}

    subgraph CODE[code_sg]
        scaf[scaffold_code<br/>deterministic skeleton + trace comments] -->|Send per class| cu[Coder: fill bodies]
        cu --> drift0[detect_drift<br/>must be empty]
    end
    G2 -->|approve| CODE
    CODE --> G3{{gate P4}}

    subgraph TEST[test_sg]
        td[TestDesigner per UC] --> tgate{{interrupt: review test plan}}
        tgate --> run[run_tests sandbox]
        run -->|failures and iter<3| fa[FailureAnalyst] --> fgate{{interrupt: accept fix?}}
        fgate --> run
    end
    G3 -->|approve| TEST
    TEST --> G4{{gate P5}}

    subgraph DEP[deploy_sg]
        dp[Deployer] --> smoke[docker build + smoke] -->|fail and attempt<2| dp
    end
    G4 -->|approve| DEP
    DEP --> G5{{gate P6}}
    G5 -->|approve| HUB

    HUB{{maintenance hub<br/>idle interrupt}}
    HUB -->|change_request| cp[compute_impact → ChangePlanner] --> G7{{gate: impact plan}}
    G7 -->|approve| disp[dispatch next step]
    disp -->|REQ stale| REQ
    disp -->|design stale| DES
    disp -->|code stale| CODE
    disp -->|tests stale| TEST
    disp -->|deploy stale| DEP
    disp -->|plan done| verify[check_consistency + detect_drift + run_tests] --> HUB
    HUB -->|drift_check| dd[detect_drift] --> G8{{gate: choose direction}}
    G8 -->|design ← code| dr1[DriftRepairer: design ops] --> verify
    G8 -->|code ← design| dr2[DriftRepairer: code ops] --> verify

    G1 & G2 & G3 & G4 & G5 -.->|question| ex[Explainer] -.-> G1
    G1 & G2 & G3 & G4 & G5 -.->|revise + feedback| loopback[re-enter same phase subgraph]
```

The dashed edges are simplified: `Explainer` always returns to the gate it came from (`state.pending_gate.phase`).

**Routing rules (conditional edges):**

- `gate(phase)` → `approve`: mark `phase_status[phase] = "approved"`, `commit_snapshot`, go to the next phase, or **back to `dispatch`** if `change_plan` is active. → `revise`: append `Feedback` and re-enter the same subgraph (the Architect gets the feedback plus the current model, and emits a delta, not a regeneration). → `question`: `Explainer`, then the same gate. → `edit` (UI edited PlantUML/REQ table): the store parses it into ops, `check_consistency`, then the same gate with the diff shown. → `change_request` / `drift_check`: allowed from any gate after P4, and go to the hub branch.
- **Change propagation is data-driven:** `compute_impact` (deterministic trace closure from the CR's seed IDs) marks artefacts `stale`. `ChangePlanner` turns this into an ordered `ChangePlan.steps` (always in the order REQ → design → code → tests → deploy, skipping clean ones). `dispatch` is a router node that reads the first unfinished step and returns `Command(goto=<subgraph>, update={"scope": step.element_ids})`. Each subgraph honours `state.scope`, so the Architect only touches the scoped elements and `scaffold_code` only regenerates affected classes. After each step's gate, control returns to `dispatch`. **So a code-only bug fix visits CODE→TEST only, and a new requirement visits all five.** The demo can show this live, with the traversed path highlighted.
- Loop counters live in `state.loop_counters[<loop>]`. Exceeding one leads to the phase gate with `GateRequest.reason = "budget_exhausted_loop"` and the open findings attached (hand back, NFR-06).

## 3. Communication and state

### 3.1 What lives where

| In LangGraph state (checkpointed, small) | On disk in the artefact store (git, source of truth) |
|---|---|
| IDs, phase status, content **hashes**, loop counters, gate requests, the active `ChangePlan`, budget snapshot, event log for the UI | Requirements model, design model JSON, rendered `.puml/.svg`, code, tests, deploy files, `trace.json`, reports, `RUN-LOG.md` |

Rule: **no artefact content in state**. Nodes load slices from the store by ID. This keeps checkpoints small and resumable, and avoids two truths.

```python
class EnvState(TypedDict):
    showcase: str
    run_id: str
    phase: Phase                                  # P1..P7
    phase_status: dict[Phase, Literal["pending", "draft", "approved", "stale"]]
    versions: dict[ArtefactKey, str]              # artefact -> git blob hash at last approval
    scope: list[ElementId] | None                 # restricts agents during change propagation
    pending_gate: GateRequest | None
    feedback: list[Feedback]                      # developer feedback for the current phase
    findings: list[FindingRef]                    # critic/consistency/drift findings (IDs + severity)
    loop_counters: dict[str, int]
    change_plan: ChangePlan | None
    test_summary: TestSummary | None              # per-REQ pass/fail, counts
    budget: BudgetSnapshot                        # tokens today, remaining estimate, cache hits
    events: Annotated[list[AgentEvent], operator.add]   # "Architect: 12 ops on logical view (cache hit)"
```

### 3.2 Message formats

Agents never talk to each other in prose. Every LLM agent returns an `AgentResult` envelope, validated by Pydantic:

```python
class AgentResult(BaseModel):
    agent: str
    inputs: dict[ArtefactKey, str]   # hashes of the slices it saw -> provenance + cache key
    kind: Literal["ops", "questions", "findings", "plan", "answer", "fix_proposal"]
    ops: list[ModelOp] = []          # add/update/remove/link element by stable ID (owned by artefact area)
    questions: list[ClarifyingQuestion] = []
    findings: list[Finding] = []
    rationale: str                   # max ~3 sentences; stored to A13/A14 and shown at the gate
```

`GateRequest(phase, summary, diff: list[ModelOp], findings, actions: list[Action], reason)` goes to the UI, and the UI resumes with `Command(resume=DevMessage(kind="button"|"text"|"edit", ...))`.

### 3.3 Routing developer chat

Two stages: **deterministic first, LLM second.** Buttons (Approve / Revise / Edit / Run drift check) and clicks on IDs (navigation) never call the LLM. Free text goes to the `Router` with a ~300-token context: the message, the current phase, and the list of `ID: name` entries. It returns `Intent(kind ∈ {approve, revise, question, change_request, drift_check, other}, target_ids, cr_kind)`. When confidence is low, it asks back, which is cheap and good for C3. Router results are cached like any call.

## 4. Budget engineering (DeepSeek daily limit)

All calls go through `src/env/llm/client.py::LLMClient`, which is the only module that imports the OpenAI SDK.

| Mechanism | Design |
|---|---|
| **Response cache** | SQLite `.cache/llm.sqlite`. Key = `sha256(model, agent, prompt_template_version, output_schema_version, canonical_json(messages), temperature)`. Temperature is 0, and the inputs are canonical (sorted keys, IDs, no timestamps). Because the context holds *slice hashes and content*, an unchanged slice means a cache hit, so resuming or re-running an approved phase is free. |
| **Modes** | `ENV_LLM_MODE=live \| record \| replay`. Demo: P1–P6 of the small showcase in `replay` (we say so on stage), and the P7 change in `live`. `replay` miss → falls back to live and logs it. |
| **Token ledger** | Table `calls(run_id, agent, node, prompt_tok, completion_tok, cached, latency, ok, error)`. The UI shows "today: 41k tokens · Architect 48 %". This is report data for C6 (small vs. medium vs. large). |
| **Context minimisation** | Each `AgentSpec.reads` names slices, and `ContextBuilder` serialises them compactly (IDs + names + signatures, no rendered PlantUML, no prose that isn't needed). Large showcase: map over classes / UCs (`Send`) instead of one huge prompt. A stable system-prompt prefix first, so provider-side prefix caching helps if OpenRouter/DeepSeek applies it. |
| **Patch outputs** | Agents emit `ModelOp` deltas, not whole documents, so completion tokens scale with the change, not the project (critical for P7). |
| **JSON retries** | JSON mode/`response_format` when available. On a Pydantic error: **one repair call containing only the invalid output + the validation errors + the schema**, not the original context. Max 2 repairs, then `AgentError` goes to the gate with "retry / edit manually" (ENV-05). |
| **Limit hit mid-run** | OpenRouter 402/429 or a key-limit response → `BudgetExhausted`. The node raises before writing anything (nodes are **idempotent**: apply ops + commit happen only after a successful result), and the graph routes to `gate(reason="budget_exhausted")`. The checkpoint holds the position, and tomorrow `resume` re-runs the node, with earlier calls answered from the cache. |
| **Soft guard** | `BudgetGuard` reads remaining credit (OpenRouter key-info endpoint, to verify) and has per-phase estimates. It warns at 80 % and refuses to *start* a phase that likely won't finish. Hard caps per agent per run. Target to measure in W1: small showcase P1–P6 ≤ ~150k tokens. |

## 5. Q8: code generation, own thin agent vs. Codex CLI

**Recommendation: own thin `Coder` agent on top of a deterministic skeleton.** Codex is not used at runtime. We use it while *building* the environment (logged in `ai-tool-log.md`).

The pipeline is `scaffold_code` (Python, via `adapter.scaffold(design_model)`): it emits packages, classes, attributes, method signatures, enums and `# trace: <ID>` comments **deterministically from the design class diagram**. The `Coder` then fills bodies one class at a time, with that class's sequence diagrams as the call script. `detect_drift` runs immediately and must be empty.

| | Own thin agent | Codex CLI wrapped as tool |
|---|---|---|
| C5 / ENV-31 "classes from diagram appear in code" | **By construction** (skeleton) | Hope + check afterwards |
| Trace comments, code-map | Deterministic | Must be prompted; unreliable |
| Budget | 1 small call per class, cacheable | An agentic loop re-reads files over many turns; unpredictable and not cacheable |
| Scoped regeneration in P7 | Only `scope` classes | Hard to confine |
| Least privilege (LLM06) | No shell, writes only `03-code/**` | Its own shell/file loop; needs its own sandbox config |
| C4 explainability | Our node, our prompt | Black box inside our graph |
| Effort | ~1–2 days | ~1 day to wrap, plus debugging its behaviour with DeepSeek |

Codex would mostly save body-writing effort, and that is the part that earns no credit. If the large showcase needs stronger implementation, a `CodexBackend` behind the same `CodeGenerator` interface is a **W4 stretch** and report material ("we compared"), not core.

## 6. Guardrails (security lecture, OWASP LLM01/05/06/10)

- **Least privilege by construction:** agents have no generic tools. Writes go through `ArtefactStore.apply(ops, agent)`, which checks `AgentSpec.writes` (path/element-kind allowlist): `Coder` → `03-code/**`, `TestDesigner` → `04-tests/**`, nobody → `00-input/**`. Violations are rejected and logged.
- **No shell for LLM agents.** Executable actions are fixed, parameterless-for-the-LLM commands: `adapter.run_tests()`, `docker build`, `compose up` + smoke request. Each runs with a timeout.
- **Sandbox:** tests run in a container with `--network none`, CPU/memory limits and a *copy* of the workspace. Deploy smoke tests run in an isolated compose network. `OPENROUTER_API_KEY` is never passed into containers.
- **Human oversight:** every artefact change passes a gate with a diff. Fixes from `FailureAnalyst` are *proposals* until accepted. Each approval is a git commit, so any step can be rolled back.
- **Prompt-injection surfaces:** (1) the developer description and chat are trusted-ish but still only produce typed ops. (2) **Indirect injection: manually edited code, docstrings, test output and container logs** are read back by `DriftRepairer` / `FailureAnalyst`. They are wrapped in `<untrusted_data>` delimiters, truncated, and their outputs can only be schema-validated ops in that agent's allowlist. (3) PlantUML: we render our *canonical* output with `PLANTUML_SECURITY_PROFILE=SANDBOX` (no `!include` of URLs or files).
- **LLM05:** LLM output is never `eval`'d. Code only runs inside the sandbox. Ops are validated before apply.
- **LLM10:** iteration caps, `BudgetGuard`, per-agent token caps.

## 7. What stands out, and how we document it for C4

1. **Design-by-construction:** a deterministic skeleton from the class diagram, with the LLM filling only bodies. Drift is zero right after generation, and we can prove it live.
2. **Patch-based agents on a typed model:** every gate shows *what changed* as a diff of IDs. This is the basis for C2 and C3.
3. **Data-driven change routing:** the trace graph decides which agents run, and the demo shows two CRs taking different paths through the same graph. This is the strongest answer to "not a fixed script".
4. **Information barrier for test oracles** (TestDesigner can't see bodies), so the "test fails on injected bug" (C7) is honest.
5. **Hybrid critic:** deterministic Lakeside rules + an LLM for semantic smells. Findings are tagged with their source.
6. **Budget-native and reproducible:** replay cache, token ledger, resumable runs, with real numbers in the report.
7. **Self-documenting architecture:** `scripts/gen_arch_docs.py` exports `graph.get_graph(xray=True).draw_mermaid()` and the `AgentSpec` registry into `docs/architecture/overview.md`. **The architecture diagram cannot drift from the code**, which applies our own P7 idea to ourselves.

**C4 slide:** left, the generated graph (collapsed to the phase level with the hub). Right, the roster table with five columns (agent · responsibility · reads → writes · tools · stop). Bottom strip: "1 model (DeepSeek V4.1 Flash) · roles differ by context, tools, schema · deterministic orchestrator, LLM only where judgement is needed · token ledger: X k tokens per small run".

## 8. Risks and cuts

| Risk | Mitigation |
|---|---|
| LangGraph learning curve (interrupts inside subgraphs, `Command` from gates) | W1 spike: 3 nodes + 1 gate + SqliteSaver + resume, before anything else |
| DeepSeek JSON reliability for nested `ModelOp`s | Flat op schema; repair call; measure the failure rate in `failure-log.md` |
| Budget exhausted during development | `record` mode from day 1; develop against cached runs; don't develop on demo day |
| Scope-restricted regeneration produces inconsistencies | `verify` node (consistency + drift + tests) after every CR; findings go to the gate |
| Gate fatigue in the demo (too many approvals) | "Auto-approve if no findings" toggle for replayed phases |

**Cut order if time runs short:** (1) Codex backend; (2) second-language deploy templates; (3) Router LLM (buttons + slash commands like `/cr`, `/why REQ-03` are enough); (4) the separate test-plan gate (merge into the P5 gate); (5) the LLM part of the critic (keep the deterministic rules); (6) per-class `Send` fan-out (one sequential loop). **Never cut:** gates, change dispatch via the trace graph, the test→fix→rerun loop, drift detection, and the cache/ledger.

## 9. Assumptions about other areas

| Area | What I assume they provide (interface) |
|---|---|
| **Artefact model & traceability** | `ArtefactStore` with `load_slice(ids \| keys) -> Slice`, `apply(ops: list[ModelOp], agent) -> Version` (validates, enforces the allowlist, commits), `diff(v1, v2)`. Stable IDs (`REQ-nn`, `UC-nn`, `CLS-…`, `OP-…`). `ModelOp` is a **flat** `{op, element_kind, id, fields, links}` record. `TraceGraph.impacted(seed_ids) -> dict[ArtefactKey, list[ElementId]]`. |
| **Consistency / drift / change** | `consistency.check(model) -> list[Finding(rule, severity, element_ids, source="rule")]` (deterministic, no LLM). `detect_drift(model, adapter) -> DriftReport` grouped into clusters. Impact computation is theirs; **ordering and agent dispatch are mine**. |
| **Testing & deployment** | `LanguageAdapter.scaffold(design) -> files`, `run_tests() -> TestResult(per_test: status, req_ids, message)` executed in the sandbox runner. A deploy template per adapter. A smoke-test contract (`GET /health` or a CLI exit code). The test file naming / markers carry REQ IDs. |
| **UX / demo / showcases** | The UI drives the graph via `graph.stream(..., stream_mode="updates")` and resumes with `Command(resume=DevMessage)`. It renders `GateRequest` (summary, diff, findings, action buttons) and the `events` timeline + budget meter. ID clicks are handled client-side by navigation (no graph call). The demo uses `replay` mode for the pre-approved phases. |
