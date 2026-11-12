# Open Questions

Living list. When a question is resolved, link the ADR and move it to *Resolved*.

| # | Question | Why it matters | Options on the table | Owner | Status |
|---|---|---|---|---|---|
| Q1b | How do Torsten and Valeria split the work? | Planning, report ownership | Proposal: Torsten = orchestration, LLM layer, agents P1–P3, MCP, UI; Valeria = model, renderers, adapter/drift/impact, testing/deploy ([plan §5](implementation-plan.md)) | both | proposed |
| Q14 | Accept ADRs 0002, 0007–0012 (Proposed) and the implementation plan? | Start of W1 | review together | both | open |
| Q15 | Live requirement-change propagation on medium or small showcase in the demo? | Presentation honesty, time | decide after W3 timing | both | open |
| Q12 | Confirm deadlines (slides vs requirements PDF differ) | Planning | Ask on forum | | open |
| Q16 | Valeria's GitHub username → add her as collaborator | She can't push, review or merge; no attribution possible | — | Torsten | open |
| Q17 | Get GitHub Pro (Student Developer Pack) to enable branch protection on `main`? | Until then only hooks + CI make direct pushes visible (ADR 0012) | Pro via Student Pack · make repo public | both | open |

## Resolved

| # | Question | Resolution |
|---|---|---|
| — | How do we document decisions? | [ADR 0001](decisions/0001-record-decisions-as-adrs.md) |
| Q1 | Who is the second group member? | Valeria |
| Q5a–f | UML notation, source of truth, class levels, IDs, editing | PlantUML rendered from a Pydantic model, round-trip editing — [ADR 0006](decisions/0006-design-model-as-source-of-truth.md) |
| Q2, Q3 | Language and orchestration? | Python + LangGraph — [ADR 0005](decisions/0005-python-and-langgraph.md) |
| Q4 | Which LLM? | DeepSeek V4.1 Flash via OpenRouter, daily budget — [ADR 0004](decisions/0004-llm-deepseek-via-openrouter.md) |
| Q6 | Artefact store + trace model? | `model.json` + git per showcase, generated `trace.json` — [plan §1–2](implementation-plan.md) |
| Q7, Q8, Q9b, Q10 | UI, code generation, 2nd language, showcases | Proposed in ADRs [0010](decisions/0010-ui-fastapi-htmx-sse.md), [0008](decisions/0008-agent-roster-and-orchestration.md) (own CodeAgent, skeleton + bodies), [0007](decisions/0007-python-ast-tree-sitter-for-others.md), [0011](decisions/0011-showcase-projects.md) |
| Q13 | Local model (Ollama) as fallback? | No — we use the OpenRouter key the lab gave us; robustness via replay cache + fallback video (NFR-03 v0.2, [discussion](discussions/2026-11-12-documentation-workflow.md)) |
| Q11 | Build on Claude Code? | Moot — own environment, DeepSeek only |
| Q9 | Target language(s) of generated software? | Multiple, via language adapters — [ADR 0003](decisions/0003-multi-language-via-adapters.md) |
