# Roadmap

> **Superseded in detail by [implementation-plan.md](implementation-plan.md)** (week plan with owners and done-criteria, §5/§6). This file keeps the original outline; update the plan, not this file.

Plan backwards from the **earliest possible presentation date: Mon 7 Dec 2026**. If we get the
14 Dec slot, the extra week is buffer, not scope.

| Week | Dates | Goal | Done when |
|---|---|---|---|
| W1 | 9–15 Nov | **Decide + walking skeleton** | Q2–Q8 resolved as ADRs; orchestrator with approval gates + artefact store + requirements agent (clarifying questions) running end to end in a minimal UI |
| W2 | 16–22 Nov | **Design phase** | UML generated + rendered; refinement loop updates all diagrams; design critic checks consistency rules; thin code agent; Python adapter extracts structure |
| W3 | 23–29 Nov | **Wings after code** | Test agent (derive, run, explain, re-run); deploy agent (Docker + smoke test); drift detection + impact analysis; **small showcase end to end** |
| W4 | 30 Nov – 6 Dec | **Showcases + demo** | Medium and large showcases run (failures documented); 2nd language adapter; demo rehearsed twice within 12 min; fallback video recorded; slides done |
| — | 7 or 14 Dec | Presentation | |
| — | by 16 Dec | Code submission | Repo clean, README + docs final, showcases with all artefacts |
| — | 17–30 Dec | Individual reports | 6 pages each, built from ADRs, traceability, report-notes |

## Course dates to keep in mind

- Lectures: Mon 10 Nov, Mon 17 Nov (ask instructors about open questions Q11, Q12 there)
- 24 Nov and 1 Dec: no lecture → full project days

## Risks

| Risk | Mitigation |
|---|---|
| LLM API outage / rate limits during demo | Fallback provider (NFR-03), cached runs, recorded fallback video |
| Scope creep in the UI | Chat + artefact panes only (out of scope: polish) |
| Second language adapter eats time | Stretch goal in W4; Python path must be complete first |
| Diagram ↔ code sync harder than expected | Start drift detection early in W3; document limits honestly (it's graded) |
