# Architecture of the Environment

> **DRAFT** — kick-off idea. The current architecture (6 agents, MCP server, deterministic core) is in
> [implementation-plan §2](../implementation-plan.md) and ADR 0008; this file will be rewritten from the
> agent registry once code exists.
> This file becomes the "architecture section" of the report (C4): agents, responsibilities, tools,
> LLMs, communication, artefact storage and synchronisation.

## 1. Big picture

```mermaid
flowchart TB
    Dev([Developer])
    UI["UI: chat + artefact views<br/>(requirements · diagrams · code · tests · trace)"]
    Orch["Orchestrator<br/>phase state machine + approval gates"]

    subgraph Agents
        RA[Requirements agent<br/>asks clarifying questions]
        DA[Design agent<br/>UML]
        DC[Design critic<br/>consistency + coverage]
        CA[Code agent<br/>thin]
        TA[Test agent<br/>derive · run · explain]
        PA[Deploy agent]
        MA[Consistency / change agent<br/>drift + impact analysis]
    end

    Store[("Artefact store (per showcase)<br/>requirements · UML · code · tests · deploy · trace model")]
    Tools["Tools / MCP servers<br/>render UML · run tests · docker · files · code parser"]

    Dev <--> UI <--> Orch
    Orch --> RA & DA & DC & CA & TA & PA & MA
    RA & DA & DC & CA & TA & PA & MA <--> Store
    Agents --- Tools
```

## 2. Agents (to be filled as they are built)

| Agent | Responsibility | Reads | Writes | Tools | LLM | Phase |
|---|---|---|---|---|---|---|
| Orchestrator | Phase flow, approval gates, routing developer messages | all | state | — | | all |
| Requirements | Vague description → structured REQs; clarifying questions | description, chat | requirements | — | | P1 |
| Design | REQs → UML set | requirements | diagrams | render | | P2/P3 |
| Design critic | Consistency rules, coverage, design smells | requirements, diagrams | review report | — | | P3 |
| Code | Design → code skeleton + implementation | diagrams | code | files | | P4 |
| Test | REQs/use cases/sequences → tests; run; explain failures | requirements, diagrams, code | tests, test report | test runner | | P5 |
| Deploy | Deployment diagram → Dockerfile/compose/start script; smoke test | diagrams, code | deploy files | docker | | P6 |
| Consistency/change | Impact analysis, drift detection, propagation | everything | proposals | code parser | | P7 |

## 3. Artefact model and traceability

_TBD (Q6)._ Planned: stable IDs (`REQ-nn`, `UC-nn`, …) and a trace model linking requirement → diagram
element → code symbol → test.

## 4. Synchronisation and drift detection

_TBD._ Planned: deterministic extraction of the code's structure (AST) diffed against the class diagram;
LLM proposes the repair; developer chooses the direction (update diagram vs. update code).

## 5. Security / guardrails

_TBD._ From the agents lecture: least privilege per agent (e.g. tester cannot write code), sandboxed
execution of generated code, approval before destructive actions, iteration budgets / stopping conditions.

## 6. UML of the environment itself

_TBD._ Use case, component and sequence diagrams of our own system go in `docs/architecture/diagrams/`.
