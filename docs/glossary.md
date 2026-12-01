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
| **Check** | A test run or a deterministic rule that passed on the current files (e.g. "tests pass", "app answers its health check"). Never a proof: we avoid *verify* / *verification*, which mean a formal proof that a property holds. |
| **`verifies` (trace link)** | Model link from a test case to the requirement or criterion it tests (standard name of the requirement→test relation). It says *which* requirement a test is about, not that the requirement is proven. |
| **Ticket state `verified`** | Stored value meaning "the fix is in, its regression test and all other tests pass"; the UI shows it as *fixed · tests pass*. |
