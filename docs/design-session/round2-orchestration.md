# Design session, round 2: Orchestration cross-review

> **Status:** proposal (round 2). Refines [round1-orchestration](round1-orchestration.md) after reading artefact-model (AM), consistency (CO), testing-deployment (TD) and ux-demo (UX).

## 1. Agreements (adopted as-is)

| From | Interface | How orchestration uses it |
|---|---|---|
| AM §2 | `ModelPatch{agent, phase, ops: list[Op], summary}`. `Op{op ∈ add/update/remove/rename/link/unlink/move, target (ID or "$handle"), collection, fields, reason}`. Code assigns the IDs. | **This replaces my `ModelOp`.** Every LLM agent that changes the model returns a `ModelPatch`. |
| AM §2/§4 | `validate_patch()` (dry run, returns `Finding`s) and `apply_patch()` + one git commit per approved step | Validation runs *before* the gate (the diff shown is valid). Apply + commit run *only after* approval, and only the orchestrator calls them (`commit_step` node). |
| AM §1 | `ProjectModel` incl. first-class `BusinessRule`, `AcceptanceCriterion` (`AC-001.1`, Given/When/Then), numeric IDs `PREFIX-NNN` | Context slices are built from it. UX's `CLS-Booking`-style IDs become numeric. |
| AM §3 | `TraceGraph.trace_up/trace_down`, `trace.json` as an export | Used by the change dispatch and the UI. |
| CO §1 | `LanguageAdapter` (`extract_structure`, `extract_calls`, `scaffold`, `replace_symbol`, `insert_member`, `run_tests`, `deploy_template`, `locate`) | `scaffold_code`, `run_tests` and the code-patch nodes call only this interface. |
| CO §2/§3 | Three-way drift with a baseline, `DriftReport` with classification + proposed direction, and the **protection rule** for hand-edited symbols | `detect_drift` is a deterministic node. The direction gate shows CO's grouped actions. |
| TD §1–3 | `TestCase` with `oracle{ref, quote}`, `technique` and `smoke`. The context firewall uses `read_public_interface` **rendered from A7, not from code**. Failure classes `CODE_BUG / TEST_BUG / SPEC_AMBIGUITY / ENV_OR_DRIFT`. Caps: 3 per test case, 10 Analyst calls per run, stop on the same failure signature twice. | Taken over verbatim as the loop limits of `test_sg`. |
| TD §5 | Deploy = Jinja templates from the deployment model, with the LLM filling only gaps (JSON) | The Deployer becomes thin (one call). |
| UX §1 | FastAPI + HTMX + SSE. `graph.astream(stream_mode=["updates","custom"])`. `POST /runs/{id}/resume` sends `Command(resume=DevMessage)`. | Progress events go through the **custom stream writer** into `events.jsonl`, **not** into `EnvState` (this drops my `events` field so checkpoints stay small). |

## 2. Conflicts and resolutions

| # | Conflict | Resolution |
|---|---|---|
| R1 | **Impact analysis owner.** CO's `suspect()` traversal + per-element status vs. my `compute_impact` + `ChangePlanner`. | **CO owns impact** (`suspect(changed) -> {layer: [(id, Reason)]}`), and it replaces `compute_impact`. **Orchestration owns dispatch**: `plan_change` turns the suspect layers into `ChangePlan.steps` in CO's fixed order, deterministically. The LLM is used only to map CR free text to seed IDs + kind. My "ChangePlanner agent" shrinks to that one call inside the **ChangeAgent**. |
| R2 | **Gates during a CR.** CO wants one gate per layer, and my dispatch re-enters the phase subgraphs. | These are the same thing: each dispatched subgraph ends at its phase gate with `scope` set. Layers that are clean are skipped. A layer the developer confirms unchanged → `confirmed-unchanged`. |
| R3 | **Op naming.** CO uses `RenameElement`, `AddOperation`, …; AM uses `Op{op:"rename"}`. | There is one wire format, AM's `Op`. CO's names become **Python constructor helpers** (`ops.rename(id, new)`) that emit `Op`. There is one apply/undo path. |
| R4 | **Python parsing.** CO D-01 uses `ast` for Python, while ADR 0003 says tree-sitter. | I support CO: `ast` for Python, tree-sitter for TS, behind the same adapter interface. This needs an **amendment to ADR 0003** (proposed status). The orchestration doesn't care which parser is used. |
| R5 | **BusinessRule.** CO needs it, AM has it, and UX's demo CR (24 h cancellation) depends on it. | Make it **Must** in AM's cut list. The DesignAgent prompt requires `rule_ref` on guards and self-messages. |
| R6 | **TestCase shape and IDs.** AM has `TST-001` + `arrange/act/expected`. TD has `TC-017`, `oracle`, `technique`, `expected_values`, and `REQ-04/AC-2` refs. | Use AM's `Element` subclass with TD's fields added (`oracle`, `technique`, `inputs`, `expected_values`, `smoke`). The prefix is **`TST`**. Oracle refs use AM IDs (`AC-004.2`). The pytest marker is `@pytest.mark.trace("TST-007")`, which covers both TD's `tc` and CO's `trace`. |
| R7 | **Agent names.** "test agent", "Test Designer/Writer", "change agent", "consistency agent", "design agent". | Use the roster names below everywhere. "Consistency agent" **is not an agent**: drift, rules and impact are deterministic modules (`consistency/`). That is a point *for* C4 ("LLM only where judgement is needed"). |
| R8 | **P5 parallel to P4** (TD fork after P3). | Keep the UI phase order P4 → P5 (easier to follow in the demo). The firewall holds anyway, because the test agent reads the interface rendered from A7. A parallel `Send` fork of TestAgent plan + CodeAgent is a W4 optimisation. |
| R9 | **SPEC_AMBIGUITY → P1** (TD). | Adopted. FailureAnalyst emits a CR with seed `REQ-…` and goes to `plan_change` → dispatch. This is the cross-phase loop example on the C4 slide. |
| R10 | **Chat routing.** UX routes "to the current phase's agent"; I proposed a Router. | Chips, buttons and ID clicks are deterministic. Free text goes to `classify_intent` (an LLM-assisted *function* of the orchestrator, ~300 tokens, cached), with the current phase's agent as the default target. It is not a separate agent. |
| R11 | **"Why?"** UX answers it instantly from `DesignDecision`, while I proposed an Explainer agent. | The instant path needs no LLM. "Ask more" / "Show alternative" uses the **current phase agent in `explain` mode**, which has a read-only tool set and returns either an answer or a `ModelPatch` proposal. The separate Explainer is dropped. |
| R13 | **LLM-assisted matching** (CO pass 4) and the Lakeside L3 critic | These go through `LLMClient` with the tag `agent="drift_match"` or `"critic"`, so they are logged and cached. When the budget runs out they degrade to "ambiguous" or rule-only. |

## 3. Scope reality check

Eleven separately tuned agents (about 0.5–1 day each) is too many for 2 people × 4 weeks next to the adapters, renderers, UI and showcases. C4 rewards a **clearly argued** roster, not a large one. Several round-1 agents were really *modes* or *functions*.

**Revised roster: 6 LLM agents + LLM-assisted functions + deterministic nodes**

| Agent | Absorbs | Why it is a separate agent (C4 argument) | Week |
|---|---|---|---|
| **RequirementsAgent** | Elicitor, SPEC_AMBIGUITY clarifications | Dialogue role and its own stop condition (no open issues) | W1 |
| **DesignAgent** | Architect, explain mode, design←code semantic fill | The only writer of the design views | W2 |
| **DesignCritic** | LLM part of the review only | Independent context: sees the model + rule findings, not the designer's reasoning | W2 |
| **CodeAgent** | Coder, code←design repair bodies | Writes only `03-code/**`, one symbol/class per call | W2 |
| **TestAgent** | Test Designer + Writer (2 prompts) | **Firewall:** no code access | W3 |
| **FailureAnalyst** | — | **Opposite privilege:** reads code + traceback, *proposes* patches only | W3 |

- **LLM-assisted functions** (one call each, no loop, no tools): `classify_intent`, `change_seeds` (the ChangeAgent call from R1), `deploy_fill`, `drift_match`.
- **Deterministic nodes:** `render_views`, `check_consistency`, `scaffold_code`, `detect_drift`, `suspect`, `plan_change`, `dispatch`, `run_tests`, `deploy_verify`, `commit_step`, `gate`.

**C4 story:** "6 agents, defined by role, context, tools and privilege, under one deterministic orchestrator. The graph shows 3 loops (critic, test-fix, CR dispatch) and 1 cross-phase back-edge (spec ambiguity → P1)." The two privilege-opposed test agents and the trace-driven dispatch are the arguments that resist "a single agent would do".

**Cut further if late:** DesignCritic → rules only (that would leave 5 agents, still defensible). Never merge TestAgent and FailureAnalyst.

**Build order:** W1 spike (gate, SqliteSaver, resume, SSE) + `LLMClient` + `requirements_sg`. W2 `design_sg`, `code_sg`. W3 `test_sg`, `deploy_sg`, `dispatch`. W4 demo stages (`STAGE=<gate>` → checkpoint id), polish.

## 4. Final interface contract (orchestration)

| Element | Contract |
|---|---|
| `EnvState` | `showcase, run_id, phase, phase_status{P: pending\|draft\|approved\|stale}, versions{artefact: commit}, scope: list[ID]\|None, pending_gate, pending_patch: ModelPatch\|None, feedback, findings: list[FindingRef], loop_counters, change_plan, test_summary, budget: BudgetSnapshot`. No artefact content and no events. |
| `AgentSpec` | `name, mode ∈ {generate, revise, explain}, reads: list[SliceKey], allowed_collections, allowed_paths, tools, prompt_file, output_schema, max_calls, max_repairs=2`. The registry is `agents/registry.py`, and the docs and the C4 slide are generated from it. |
| Agent output | `AgentResult{agent, inputs: {slice: hash}, patch: ModelPatch\|None, questions, findings, file_patches: list[FilePatch], rationale}` |
| `GateRequest` (interrupt payload) | `{gate, phase, summary, next_action, patch, file_patches, findings, artefact_refs, options, reason ∈ normal\|loop_exhausted\|budget_exhausted\|agent_error, est_tokens}` |
| Resume | `Command(resume=DevMessage{kind: button\|chip\|text\|edit, action, text, selected_op_idx})` via `POST /runs/{id}/resume` |
| Progress | custom stream `{agent, phase, msg, level, tokens, cached}` → SSE + `events.jsonl` |
| `ChangePlan` | `{cr_id, kind, seeds: list[ID], steps: [{layer, subgraph, scope: list[ID], status}]}`, built from CO `suspect()` |
| `LLMClient.call` | `(agent, template, slices, schema) -> parsed`. Cache key `sha256(model, agent, template_v, schema_v, canonical_messages)`. Modes `live\|record\|replay`. Raises `BudgetExhausted`, which routes to a gate with `reason=budget_exhausted`. |
| Loop caps | critic 2 rounds · test fix 3/test case, 10 Analyst calls per run · deploy 2 builds · JSON repair 2 · RequirementsAgent 2 question rounds |
| Write rule | Agents never write. `validate_patch` runs before the gate; `apply_patch` + `adapter.replace_symbol` + commit run in `commit_step` after approval, checked against `AgentSpec.allowed_*`. |
