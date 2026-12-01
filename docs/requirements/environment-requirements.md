# Requirements of the Environment

> **Status: DRAFT v0.2 (2026-11-12)** — derived from the Project Requirements PDF (P1–P7, C1–C7) and the
> accepted ADRs. To be reviewed and approved by both group members. We apply to ourselves what the
> environment will do for others: IDs are stable, every requirement is testable, changes are logged below.

**Conventions.** `ENV-xx` = functional, `NFR-xx` = non-functional. Priority: **M** must (assignment
requirement), **S** should (strong differentiator), **C** could (nice to have). "Source" points to the
PDF section or ADR the requirement comes from.

## 1. Functional requirements

### Cross-cutting: workflow and developer control

| ID | Requirement | Prio | Source |
|---|---|---|---|
| ENV-01 | The developer can start a new project from a free-text description. | M | §2 |
| ENV-02 | The environment proceeds phase by phase (P1–P7); before moving on, the developer sees the produced artefacts and explicitly approves, edits, or asks for changes. | M | §3 |
| ENV-03 | In every phase the developer can discuss the current artefacts in chat (ask "why?", request alternatives). | M | §3, P2 |
| ENV-04 | The environment explains what it is doing (which agent is working, on what, with what result). | M | C3 |
| ENV-05 | Errors (LLM failure, tool failure, invalid output) are shown to the developer with a way to retry or continue manually; nothing fails silently. | M | C3 |
| ENV-06 | Every artefact element has a stable ID; the developer can navigate requirement ↔ diagram element ↔ code ↔ test in both directions. | M | C5 |

### P1 — Requirements

| ID | Requirement | Prio | Source |
|---|---|---|---|
| ENV-10 | From the description, the environment produces a structured requirements document (functional + non-functional, each with ID and acceptance criteria). | M | P1 |
| ENV-11 | When the description is incomplete or ambiguous, the environment asks clarifying questions instead of guessing, and records the answers. | M | P1 |
| ENV-12 | The developer can edit and approve the requirements document. | M | P1 |
| ENV-13 | The environment flags requirements that are not testable or are ambiguous. | S | SE basics lecture |

### P2/P3 — Design and refinement

| ID | Requirement | Prio | Source |
|---|---|---|---|
| ENV-20 | From approved requirements, the environment produces UML: use case, class, sequence and/or activity, component and/or deployment diagrams. | M | P2 |
| ENV-21 | Diagrams are rendered in the interface. | M | P2 |
| ENV-22 | The developer can comment on a diagram or request a change; the environment updates **all affected diagrams consistently**. | M | P3 |
| ENV-23 | A design review checks the diagram set against the consistency rules (Lakeside rules 1–5) and requirement coverage, and proposes fixes. | S | P3, UML lecture |
| ENV-24 | Every design element links to the requirement(s) it realises. | M | C5 |

### P4 — Code generation

| ID | Requirement | Prio | Source |
|---|---|---|---|
| ENV-30 | Code is generated from the approved design, not from the description. | M | P4 |
| ENV-31 | Classes in the class diagram appear in the code; interactions in sequence diagrams are visible as calls. | M | P4 |
| ENV-32 | Target languages are pluggable via language adapters; Python is supported first. | M | ADR 0003 |

### P5 — Testing

| ID | Requirement | Prio | Source |
|---|---|---|---|
| ENV-40 | Tests are derived from requirements and design (e.g. one per use case, sequence scenarios), not only from the code. | M | P5 |
| ENV-41 | The environment runs the tests and reports results per requirement. | M | P5 |
| ENV-42 | On failure, the environment explains the likely cause, proposes a fix, and re-runs the tests after the fix. | M | P5 |
| ENV-43 | The developer can inject a bug and see a generated test catch it. | S | C7 |
| ENV-44 | The environment reports coverage and/or mutation score. | C | Testing lecture |

### P6 — Deployment

| ID | Requirement | Prio | Source |
|---|---|---|---|
| ENV-50 | The environment generates deployment artefacts (e.g. Dockerfile + compose, or start script + config) consistent with the deployment diagram. | M | P6 |
| ENV-51 | The environment checks that the deployment runs (build + smoke test) and reports the result. | M | P6 |

### P7 — Maintenance and consistency

| ID | Requirement | Prio | Source |
|---|---|---|---|
| ENV-60 | The developer can submit a change request, bug report, or new requirement on an existing project. | M | P7 |
| ENV-61 | Before applying a change, the environment shows which artefacts are affected (impact analysis). | S | C2 |
| ENV-62 | The change propagates through requirements, diagrams, code, tests and deployment. | M | P7 |
| ENV-63 | The environment detects drift between diagrams and code (e.g. after manual code edits). | M | P7 |
| ENV-64 | On drift, the developer chooses the direction of repair (update design from code, or code from design). | M | P7 |
| ENV-65 | For languages with an adapter, drift detection is deterministic; otherwise LLM-based and marked as lower confidence. | S | ADR 0003 |

## 2. Non-functional requirements

| ID | Requirement | Prio | Source |
|---|---|---|---|
| NFR-01 | Multi-agent architecture: each agent has a defined responsibility, tool set and prompt; documented with a diagram. | M | C4 |
| NFR-02 | Least privilege: each agent only gets the tools it needs; generated code runs isolated from secrets (separate process, stripped environment without API key, working directory in the project folder, timeouts; Docker optional) — not a security sandbox; P6 only starts the generated app (`python`/`uvicorn` on the `app` package). | S | Agents/security lecture, plan §2.4 |
| NFR-03 | The demo survives an unavailable or exhausted LLM key: all LLM calls run with the group's lab-provided OpenRouter key (ADR 0004) and can be replayed from the recorded cache (`replay-strict`, ADR 0009); a recorded fallback video exists. Provider and model are configuration, not code. | M | §6, ADR 0004, ADR 0009 |
| NFR-04 | LLM cost and calls are logged per project run. | S | §6 |
| NFR-05 | All artefacts are stored as plain files (text) in a per-project folder under version control. | S | §6 |
| NFR-06 | Bounded agent loops: every agent has a stopping condition / iteration budget and hands back to the developer on failure. | M | Agents lecture |
| NFR-07 | A full small-showcase run (P1→P6) completes within a time that fits a live demo when using cached/pre-approved steps. | S | §10 |

## 3. Out of scope

- Cloud deployment (explicitly not required).
- A polished UI beyond chat + artefact views.
- Multi-user collaboration.

## 4. Change log

| Date | Change | By |
|---|---|---|
| 2026-11-09 | v0.1 drafted from the assignment and ADR 0001–0003 | Torsten (with Claude) |
| 2026-11-12 | v0.2: NFR-02 sandbox aligned with plan §2.4 (subprocess, not container); NFR-03 rewritten — the instructors allow only the lab key, so robustness comes from replay cache + fallback video, not a second provider ([discussion](../discussions/2026-11-12-documentation-workflow.md)) | Torsten (with Claude Code) |
| 2026-11-19 | v0.3: NFR-02 says what the isolation is and is not (no security sandbox) and that P6 only starts the generated app — found in the code review of 19 Nov | Valeria (with Claude Code) |
| 2026-12-01 | v0.4: ENV-51 says *checks* instead of *verifies*: a build and smoke test are checks, not a proof (lecture remark 30 Nov, [glossary](../glossary.md)) | Torsten (with Claude Code) |
