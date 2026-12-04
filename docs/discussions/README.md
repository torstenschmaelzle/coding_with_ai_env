# Discussion Log

One file per working session: `YYYY-MM-DD-topic.md`. Includes discussions between us and with AI
assistants (note which tool). Each entry ends with **Outcomes** (→ ADRs, tasks) and **Open questions**
(→ [`../open-questions.md`](../open-questions.md)).

| Date | Topic | Outcomes |
|---|---|---|
| [2026-11-09](2026-11-09-kickoff.md) | Kick-off: assignment analysis, first architecture idea, frameworks, LLM, UML decisions | ADR 0001–0006; open questions Q1–Q13 |
| [2026-11-09](2026-11-09-design-session.md) | Multi-agent design session (5 specialists + grader) | Implementation plan; ADR 0007–0011 proposed |
| [2026-11-12](2026-11-12-documentation-workflow.md) | Plan review against the PDF; documentation & attribution workflow | ADR 0012 proposed; CONTRIBUTING, commit lint, generated changelog + traceability; requirements v0.2; Q13 resolved |
| [2026-11-15](2026-11-15-w1-review.md) | W1 code review and improvements before W2 | ADR 0013 proposed; fixes on `feat/w1-hardening`; Spike B script |
| [2026-11-19](2026-11-19-code-review.md) | Merged the P1–P6 stack (#2–#11, then #7); code review of `src/env/` | 12 findings fixed on `fix/review-findings`; NFR-02 v0.3; Q21 |
| [2026-11-19](2026-11-19-first-local-run.md) | First local run P1 → P6: usability feedback (one item at a time, change propagation, no app link) | ADR 0014 proposed; Q22, Q23 |
| [2026-11-20](2026-11-20-number-guess-run.md) | Number Guess run: requirement tickets did nothing, diagram changes unchecked, 5 bugs | ADR 0016 proposed; fixes on `fix/change-sets`; Q25 |
| [2026-12-01](2026-12-01-w4-plan.md) | W4 plan: ADR 0014–0017 accepted, *check* not *verify*, the four planned items never built (env-tools, DesignCritic, test strength, cost) | ADRs accepted; W4 status table in the implementation plan; Q23–Q26 resolved; Q27 |

## Entry template

```markdown
# YYYY-MM-DD — Topic

**Participants:** … (AI tools used: …)

## Context
## Discussion
## Outcomes
- Decisions → ADR NNNN
- Tasks → …
## Open questions
```
