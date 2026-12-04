# Architecture of the Environment

> **Status: v2 (2026-12-01), as built:** agents and tools as in `src/env/agents/registry.py`
> ([ADR 0018](../decisions/0018-env-tools-and-tool-loop.md)), tools over MCP
> ([ADR 0019](../decisions/0019-agents-use-env-tools-over-mcp.md)), P3 critique
> ([ADR 0020](../decisions/0020-p3-design-critique.md)). v1 (2026-11-12) followed
> [ADR 0008](../decisions/0008-agent-roster-and-orchestration.md); consistency, drift, impact and deployment stay
> **deterministic modules**, not agents. This file becomes the report's architecture section (C4).

## 1. Big picture

```mermaid
flowchart TB
    Dev([Developer])
    UI["Web UI — FastAPI + HTMX + SSE<br/>stepper · gate bar · artefact tabs · trace focus · drift/impact panels"]
    subgraph ORCH["LangGraph orchestrator — phase state machine, approval gates, SqliteSaver"]
      direction LR
      P1[P1 requirements] --> P2[P2 design, view by view] --> P3[P3 critique ⟲ change set] --> P4[P4 code] --> P5[P5 tests] --> P6[P6 deploy ⟲ repair]
      P3 -. applied findings .-> P2
      CR[P7 tickets] --> IMP[change set → impact closure → marked review]
    end
    subgraph AG["6 LLM agents"]
      RA[RequirementsAgent] & DA[DesignAgent] & DC[DesignCritic] & CA[CodeAgent] & TA[TestAgent] & FA[FailureAnalyst]
    end
    subgraph CORE["Deterministic core"]
      STORE[("model.json + git<br/>per showcase")] & RULES[consistency rules] & DRIFT[drift + repair] & REND[PlantUML renderers] & RUN[test runner · deploy templates]
    end
    MCP["MCP server env-tools<br/>one process per agent step · only its tools · read-only · no API key"]
    LLM["LLMClient — lab OpenRouter key, DeepSeek V4.1 Flash<br/>cache · replay · token ledger"]
    Dev <--> UI <--> ORCH
    ORCH --> AG
    ORCH --> CORE
    AG --> LLM
    AG -- "tool calls (analysis steps only)" --> MCP --> CORE
```

## 2. Agents

As built (`registry.py`). Tools are granted **per step**: steps that must find their own context get read-only tools
over MCP; generation steps get a curated slice and no tools (cheaper, reproducible).

| Agent | Responsibility | Tools (MCP, per step) | Loop / cap | Phase |
|---|---|---|---|---|
| RequirementsAgent | Description → requirements with acceptance criteria; asks clarifying questions; assesses a change into a change set | `assess`: `search_model`, `read_element`, `query_trace`, `what_if`, `tickets` | ≤ 2 question rounds; tool rounds ≤ 8 | P1, P7 |
| DesignAgent | Requirements → the views, one at a time; revises a view as a delta; assesses which views a design change needs | `assess`: `read_view`, `read_element`, `query_trace`, `what_if`, `run_checks`, `tickets` | per view; tool rounds ≤ 8 | P2, P3, P7 |
| DesignCritic | Reviews the approved design before code: missing elements, unclear responsibilities, uncovered requirements, inconsistencies, names; only proposes | `critique`: `read_view`, `read_element`, `search_model`, `query_trace`, `run_checks`, `what_if` | one critique per P3 round; tool rounds ≤ 8 | P3 |
| CodeAgent | Method bodies into the deterministic skeleton, one class per call, plus the entry point | none | one call per class, in parallel | P4, P7 |
| TestAgent | Tests from acceptance criteria; **never sees the code**; the regression test that reproduces a bug | none | one call per requirement, in parallel | P5, P7 |
| FailureAnalyst | Locates a failure along the trace, names one file and the fix; read-only | `analyse`: `locate_symbol`, `read_element`, `test_results`, `run_output`, `history`, `query_trace` | ≤ 2 repair rounds; tool rounds ≤ 8 | P6, P7 |

The tool loop (ADR 0018) stops when the model answers, or at the step's round cap (8), a 60k-token budget, 120 s, or
a third identical call; a cut only withdraws the tools. Tool rounds run without JSON mode (DeepSeek ignores tools in
JSON mode), then one structured answer follows.

Why several agents and not one (C4): context isolation (budget), the test-oracle firewall, opposite
privileges, an independent critic through information barriers, and addressable units for change
propagation — details in [ADR 0008](../decisions/0008-agent-roster-and-orchestration.md).

## 3. Artefact model and traceability

One Pydantic `ProjectModel` per showcase (`model/model.json`) is the source of truth
([ADR 0006](../decisions/0006-design-model-as-source-of-truth.md)); PlantUML, SVG, trace matrix and test
plan are generated from it. IDs (`REQ-004`, `CLS-002`, `TST-007`, …) are assigned by code, never by the
LLM. Full model: [implementation-plan §2.2](../implementation-plan.md).

## 4. Synchronisation and drift

Deterministic: Python `ast` extraction → match code symbols to design elements (`# trace:` comment,
name, signature; LLM only for ambiguous renames) → two-way diff against the `sync/NNN` git baseline →
developer picks the repair direction per finding. Change requests go through `compute_impact` →
impact preview → `dispatch` to the affected phases only. Details: [implementation-plan §2.3](../implementation-plan.md).

## 5. Security / guardrails

- Least privilege per agent (table above); the TestAgent cannot read code, the FailureAnalyst cannot write.
- Generated code runs in a stripped subprocess: no API key in its environment, confined to the
  project folder, with timeouts (NFR-02).
- Every agent loop has an iteration cap and hands back to the developer (NFR-06); tool loops stop in layers (round
  cap, token budget, time, repetition — ADR 0018).
- Agent tools are read-only and addressed by ID; each tool-using step talks to its own env-tools MCP server, started
  with only that step's tools and without the API key in its environment (ADR 0019).
- The OpenRouter key lives only in `.env` (git-ignored) and is never passed to generated code or logs.

## 6. UML of the environment itself

Planned in `docs/architecture/diagrams/` once the registry exists (W4): component diagram from the
registry, sequence diagram of one change request.
