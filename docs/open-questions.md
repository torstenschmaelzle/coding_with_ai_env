# Open Questions

Living list. When a question is resolved, link the ADR and move it to *Resolved*.

| # | Question | Why it matters | Options on the table | Owner | Status |
|---|---|---|---|---|---|
| Q1b | How do Torsten and Valeria split the work? | Planning, report ownership | Proposal: Torsten = orchestration, LLM layer, agents P1–P3, MCP, UI; Valeria = model, renderers, adapter/drift/impact, testing/deploy ([plan §5](implementation-plan.md)) | both | proposed |
| Q14 | Accept ADRs 0007–0011 (Proposed) and the implementation plan? | Start of W1 | review together | both | open |
| Q15 | Live requirement-change propagation on medium or small showcase in the demo? | Presentation honesty, time | decide after W3 timing | both | open |
| Q12 | Confirm deadlines (slides vs requirements PDF differ) | Planning | Ask on forum | | open |
| Q13 | May we use a local model (e.g. Ollama) as fallback if the daily budget runs out during the demo? | Demo robustness (NFR-03) | Ask instructors | | open |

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
| Q11 | Build on Claude Code? | Moot — own environment, DeepSeek only |
| Q9 | Target language(s) of generated software? | Multiple, via language adapters — [ADR 0003](decisions/0003-multi-language-via-adapters.md) |
