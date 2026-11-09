# Glossary

| Term | Meaning in this project |
|---|---|
| **Environment** | The system we build: the multi-agent tool that supports the developer through P1–P7. |
| **Showcase** | A software project developed *with* the environment (small / medium / large). |
| **Artefact** | Anything the environment produces for a showcase: requirements, diagrams, code, tests, deployment files, reports. |
| **Artefact store** | Where a showcase's artefacts live (per-project folder under version control). |
| **Stable ID** | Identifier of an artefact element that survives regeneration (e.g. `REQ-03`, `UC-02`), used for tracing. |
| **Trace link** | A recorded relation between artefact elements, e.g. `REQ-03 → UC-02 → BookingService.book() → test_req03_*`. |
| **Approval gate** | Point where the orchestrator waits for the developer to approve before the next phase. |
| **Drift** | A mismatch between diagrams and code (e.g. a class in code that the class diagram doesn't have). |
| **Impact analysis** | Following trace links to list which artefacts a change will touch, before applying it. |
| **Language adapter** | Plug-in giving the core language-specific operations (extract structure, run tests, scaffold) — see ADR 0003. |
| **Design critic** | Agent that reviews the diagram set for consistency and requirement coverage. |
| **Consistency rules** | The five rules from the Lakeside case study that a diagram set must satisfy (see project brief §6). |
| **ADR** | Architecture Decision Record — one file per design decision in `docs/decisions/`. |
| **P1–P7 / C1–C7** | Phases and grading criteria from the Project Requirements PDF. |
