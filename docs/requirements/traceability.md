# Traceability: Grading Criteria ↔ Requirements ↔ Evidence

The grading guide says: *for each criterion, ask yourself what evidence you will show us.*
This matrix answers that. Fill the **Evidence** column as features land (link PRs, files, screenshots,
showcase run logs). An empty evidence cell two weeks before the demo is a red flag.

| Criterion | Covered by | Evidence in demo | Evidence in repo / report | Status |
|---|---|---|---|---|
| **C1** Phases beyond coding, connected | ENV-02, ENV-10–13, ENV-20–24, ENV-40–42, ENV-50–51, ENV-60–64 | End-to-end walk on one showcase: clarifying questions → diagrams → tests running → deployment | Showcase run logs | ⬜ |
| **C2** Alignment under change | ENV-22, ENV-61–65 | One change each: requirement, design, code; show which artefacts updated | Report: how sync works + where it fails | ⬜ |
| **C3** Usability | ENV-02–05, ENV-21 | Smooth live demo | Report: developer workflow + usability work | ⬜ |
| **C4** Agent architecture + docs | NFR-01, NFR-02, NFR-06 | Architecture slide | [`architecture/overview.md`](../architecture/overview.md), README, ADRs | ⬜ |
| **C5** Developer ↔ code connection | ENV-06, ENV-24, ENV-31 | Pick one requirement, navigate to diagram and code and back | Report: did the UML help us understand the code? | ⬜ |
| **C6** End-to-end showcases, scalability | ENV-01–65 on 3 showcases, ENV-32 | Live demo on ≥ 1 showcase | `showcases/*`, comparison small/medium/large, failure log | ⬜ |
| **C7** Artefact quality | ENV-13, ENV-23, ENV-40, ENV-43, ENV-44, ENV-51 | Generated test fails on injected bug, passes after fix | Sample artefacts + quality commentary | ⬜ |

Status: ⬜ not started · 🟨 in progress · ✅ demo-ready

## Requirement → implementation → test (filled once code exists)

| Requirement | Implemented in | Tested by | Notes |
|---|---|---|---|
| | | | |
