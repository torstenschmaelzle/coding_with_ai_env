# Open Questions

Living list. When a question is resolved, link the ADR and move it to *Resolved*.

| # | Question | Why it matters | Options on the table | Owner | Status |
|---|---|---|---|---|---|
| Q1b | How do Torsten and Valeria split the work? | Planning, report ownership | e.g. by phase (wings before vs after code) or by layer (agents vs consistency/adapters) | both | open |
| Q6 | Artefact store + trace model format? | C2, C5 — core of the project | Files in a git repo + `trace.json` · IDs in comments/notes · SQLite | | open |
| Q7 | UI? | C3, demo | Web app (FastAPI + simple frontend) · Streamlit/Gradio · notebook | | open |
| Q8 | Code generation: own agent or delegate to an existing coding agent? | Effort vs C4 | own thin agent · **Codex CLI with DeepSeek** (explicitly allowed by instructors) wrapped as a tool | | open |
| Q9b | Which second language adapter after Python? | Large showcase, drift demo | TypeScript (common for web frontends) · Java (maps best to class diagrams) | | open |
| Q10 | Which three showcase projects? | C6 | small: to-do · medium: booking/expense tracker · large: ? (multi-service / external API / real-time) | | open |
| Q11 | Is building the environment on top of Claude Code (plugin/skills) acceptable to the instructors? | Risk for C4 | Mostly moot now (DeepSeek-only, ADR 0004) | | open |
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
| Q9 | Target language(s) of generated software? | Multiple, via language adapters — [ADR 0003](decisions/0003-multi-language-via-adapters.md) |
