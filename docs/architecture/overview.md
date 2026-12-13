# Architecture of the Environment

> **Status: v3 (2026-12-12), as built:** agents as in `src/env/agents/registry.py`, one call per agent with the
> checks run by the system ([ADR 0035](../decisions/0035-one-pipeline.md)), verified repair and the seeded-fault
> loop ([ADR 0036](../decisions/0036-verified-repair-and-tickets.md)), three rounds per loop and one test per
> acceptance criterion ([ADR 0037](../decisions/0037-three-rounds-and-one-test-per-criterion.md)). v2 (2026-12-01)
> let agents call read-only tools over MCP (ADR 0018, 0019, superseded); v1 (2026-11-12) followed
> [ADR 0008](../decisions/0008-agent-roster-and-orchestration.md). Consistency, drift, impact and deployment stay
> **deterministic modules**, not agents. This file becomes the report's architecture section (C4).

## 1. Big picture

```mermaid
flowchart TB
    Dev([Developer])
    UI["Web UI — FastAPI + HTMX + SSE<br/>stepper · gate bar · artefact tabs · trace focus · drift/impact panels"]
    subgraph ORCH["LangGraph orchestrator — phase state machine, approval gates, SqliteSaver"]
      direction LR
      P1[P1 requirements] --> P2[P2 design, one call] --> P3[P3 critique ⟲ change set] --> P4[P4 code] --> P5[P5 tests ⟲ repair] --> P6[P6 deploy ⟲ repair]
      P3 -. applied findings .-> P2
      CR[P7 tickets] --> IMP[change set → impact closure → marked review]
    end
    subgraph AG["7 LLM agents, one call each"]
      RA[RequirementsAgent] & DA[DesignAgent] & DC[DesignCritic] & CA[CodeAgent] & TA[TestAgent] & CH[ChangeAnalyst] & RP[RepairAgent]
    end
    subgraph CORE["Deterministic core"]
      STORE[("model.json + git<br/>per showcase")] & RULES[consistency rules] & DRIFT[drift + repair] & REND[PlantUML renderers] & RUN[test runner · deploy templates]
    end
    LLM["LLMClient — lab OpenRouter key, DeepSeek V4.1 Flash<br/>cache · replay · token ledger"]
    Dev <--> UI <--> ORCH
    ORCH --> AG
    ORCH --> CORE
    AG --> LLM
```

## 2. Agents

As built (`registry.py`, also shown in the UI). Each agent makes **one call** with the context the system gathers
for it; the system checks its answer (consistency rules, design names, imports, drift, tests, deployment) and gives
it the findings in the next round. Every loop runs up to three rounds and ends early only on success (ADR 0037).

| Agent | Responsibility | Loop / cap | Phase |
|---|---|---|---|
| RequirementsAgent | Description → requirements with acceptance criteria and business rules; asks clarifying questions; a requirement change as a change set | ≤ 3 question rounds | P1, P7 |
| DesignAgent | Requirements → the whole design (use cases, domain, classes, sequence, states, deployment) in one call; every change is the whole design again, IDs kept by name | one call, then ≤ 3 fix calls for consistency findings | P2, P3, P7 |
| DesignCritic | Reviews the approved design before code; only proposes; marks what matters for the app | ≤ 3 refinement rounds | P3 |
| CodeAgent | The whole app in one call, merged into the designed skeleton (names, signatures, traces from the design) | one call, then ≤ 3 fix calls | P4, P7 |
| TestAgent | One test per acceptance criterion and one end-to-end test per requirement, never from the code; request tests, regression tests, tests for surviving seeded faults | ≤ 3 seeded-fault rounds per build and ticket | P5, P7 |
| ChangeAnalyst | Where a change in the developer's own words starts: requirement, design, code or bug | one call per request | P1–P7 |
| RepairAgent | Makes failing tests pass: decides whether code or test is wrong; reports design gaps and unclear requirements upstream | ≤ 3 rounds, then the developer | P5, P6, P7 |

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

- Least privilege per agent (table above); the TestAgent never sees the code, the critic and the ChangeAnalyst never write.
- Generated code runs in a stripped subprocess: no API key in its environment, confined to the
  project folder, with timeouts (NFR-02).
- Every agent loop has a cap of three rounds and hands back to the developer (NFR-06); one LLM attempt may take up to
  30 minutes, then it is repeated.
- The env-tools MCP server (`env mcp`) gives Claude Code read-only access to a project; the agents do not use it.
- The OpenRouter key lives only in `.env` (git-ignored) and is never passed to generated code or logs.

## 6. UML of the environment itself

Planned in `docs/architecture/diagrams/` once the registry exists (W4): component diagram from the
registry, sequence diagram of one change request.
