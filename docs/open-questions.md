# Open Questions

Living list. When a question is resolved, link the ADR and move it to *Resolved*.

| # | Question | Why it matters | Options on the table | Owner | Status |
|---|---|---|---|---|---|
| Q1b | How do Torsten and Valeria split the work? | Planning, report ownership | e.g. by phase (wings before vs after code) or by layer (agents vs consistency/adapters) | both | open |
| Q5a | Diagram notation? | P2 rendering, LLM output quality | **PlantUML** (all 8 needed diagram types, LLMs write it well) · Mermaid (renders on GitHub, no real use case / deployment diagrams) · draw.io XML (used in lecture, bad for LLMs) | | open |
| Q5b | Source of truth for the design: the diagram text, or a structured model from which diagrams are rendered? | C2, P3, P7 — consistency + drift checks | **structured model (JSON via Pydantic) → PlantUML rendered** (checks run on data, not on parsed text) · PlantUML files are the truth + parser for a restricted subset | | open |
| Q5c | Two class-diagram levels (domain model + design class diagram) or one? | P2 → P4 quality, drift detection | **two** (lecture style for domain, design diagram as contract with code) · one design-level diagram | | open |
| Q5d | Which diagrams are mandatory per showcase size? | Effort, C6 | see ❓ cells in [artefact catalogue](artefact-catalogue.md) | | open |
| Q5e | How are IDs carried into diagrams and code? | C5 navigation, trace model | IDs in model + `trace.json` · plus stereotypes/notes in diagrams · plus `# trace: REQ-03` comments / docstrings in code | | open |
| Q5f | Can the developer edit diagrams directly, or only via chat? | C3, P3 | chat only (simple) · chat + direct edit of the model · chat + direct PlantUML edit (needs parser) | | open |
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
| Q2, Q3 | Language and orchestration? | Python + LangGraph — [ADR 0005](decisions/0005-python-and-langgraph.md) |
| Q4 | Which LLM? | DeepSeek V4.1 Flash via OpenRouter, daily budget — [ADR 0004](decisions/0004-llm-deepseek-via-openrouter.md) |
| Q9 | Target language(s) of generated software? | Multiple, via language adapters — [ADR 0003](decisions/0003-multi-language-via-adapters.md) |
