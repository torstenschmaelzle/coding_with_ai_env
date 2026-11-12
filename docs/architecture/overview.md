# Architecture of the Environment

> **Status: v1 (2026-11-12), aligned with [implementation-plan §2](../implementation-plan.md) and
> [ADR 0008](../decisions/0008-agent-roster-and-orchestration.md).** The kick-off sketch (7 agents
> including a deploy agent and a "consistency agent") is superseded: consistency, drift, impact and
> deployment are **deterministic modules**, not agents. Once code exists, the agent table and graph are
> regenerated from the agent registry. This file becomes the report's architecture section (C4).

## 1. Big picture

```mermaid
flowchart TB
    Dev([Developer])
    UI["Web UI — FastAPI + HTMX + SSE<br/>stepper · gate bar · artefact tabs · trace focus · drift/impact panels"]
    subgraph ORCH["LangGraph orchestrator — phase state machine, approval gates, SqliteSaver"]
      direction LR
      P1[P1 requirements] --> P2[P2/P3 design ⟲ critic] --> P4[P4 code] --> P5[P5 tests ⟲ fix] --> P6[P6 deploy]
      CR[P7 change request] --> IMP[impact → plan → dispatch]
    end
    subgraph AG["6 LLM agents"]
      RA[RequirementsAgent] & DA[DesignAgent] & DC[DesignCritic] & CA[CodeAgent] & TA[TestAgent] & FA[FailureAnalyst]
    end
    subgraph CORE["Deterministic core"]
      STORE[("model.json + git<br/>per showcase")] & RULES[consistency rules] & DRIFT[drift + repair] & REND[PlantUML renderers] & RUN[test runner · deploy templates]
    end
    MCP["MCP server env-tools"]
    LLM["LLMClient — lab OpenRouter key, DeepSeek V4.1 Flash<br/>cache · replay · token ledger"]
    Dev <--> UI <--> ORCH
    ORCH --> AG
    ORCH --> CORE
    AG --> LLM
    AG -- tool calls --> MCP --> CORE
```

## 2. Agents

| Agent | Responsibility | Tools (MCP, least privilege) | Loop / cap | Phase |
|---|---|---|---|---|
| RequirementsAgent | Description → requirements with acceptance criteria; asks clarifying questions | `read_element` | ≤ 2 question rounds | P1 |
| DesignAgent | Requirements → all UML views; revises from comments; explains choices | `read_element`, `query_trace`, `run_checks` | tool loop ≤ 3 | P2, P3, P7 |
| DesignCritic | Semantic review the rules can't do; sees findings, not the designer's reasoning | `read_element`, `query_trace` | 2 rounds | P3 |
| CodeAgent | Method bodies into the deterministic skeleton, one class per call | `read_element`, `locate_symbol` | ≤ 2 repairs / class | P4, P7 |
| TestAgent | Test values from acceptance criteria; **never sees the code** | `read_element`, `query_trace` | 1 call / test group | P5 |
| FailureAnalyst | Classifies failures, explains, proposes fix or change request; read-only | `read_element`, `locate_symbol`, `run_tests` | tool loop, 3 / test | P5, P7 |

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
- Every agent loop has an iteration cap and hands back to the developer (NFR-06).
- The OpenRouter key lives only in `.env` (git-ignored) and is never passed to generated code or logs.

## 6. UML of the environment itself

Planned in `docs/architecture/diagrams/` once the registry exists (W4): component diagram from the
registry, sequence diagram of one change request.
