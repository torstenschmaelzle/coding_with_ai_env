# Open Questions

Living list. When a question is resolved, link the ADR and move it to *Resolved*.

| # | Question | Why it matters | Options on the table | Owner | Status |
|---|---|---|---|---|---|
| Q1 | Who is the second group member, and how do we split work? | Planning, report ownership | — | Torsten | open |
| Q2 | Language / runtime of the environment? | Everything | Python (matches course examples, AST tooling, pytest) · TypeScript | | open |
| Q3 | Agent framework or own orchestration? | C4, effort | LangGraph · OpenAI Agents SDK · Claude Agent SDK · PydanticAI · own loop (like course example) | | open |
| Q4 | Which LLM(s)? Budget? Local fallback? | Demo robustness, cost | Hosted (Claude / GPT / Gemini) + local Ollama fallback | | open |
| Q5 | UML notation for generated diagrams? | P2, P3, P7 parsing | PlantUML (full UML incl. component/deployment) · Mermaid (renders everywhere, weaker on component/deployment) | | open |
| Q6 | Artefact store + trace model format? | C2, C5 — core of the project | Files in a git repo + `trace.json` · IDs in comments/notes · SQLite | | open |
| Q7 | UI? | C3, demo | Web app (FastAPI + simple frontend) · Streamlit/Gradio · notebook | | open |
| Q8 | Code generation: own agent or delegate to an existing coding agent? | Effort vs C4 | own thin agent · wrap Claude Code / Codex as a tool | | open |
| Q9b | Which second language adapter after Python? | Large showcase, drift demo | TypeScript (common for web frontends) · Java (maps best to class diagrams) | | open |
| Q10 | Which three showcase projects? | C6 | small: to-do · medium: booking/expense tracker · large: ? (multi-service / external API / real-time) | | open |
| Q11 | Is building the environment on top of Claude Code (plugin/skills) acceptable to the instructors? | Risk for C4 | Ask on forum | | open |
| Q12 | Confirm deadlines (slides vs requirements PDF differ) | Planning | Ask on forum | | open |

## Resolved

| # | Question | Resolution |
|---|---|---|
| — | How do we document decisions? | [ADR 0001](decisions/0001-record-decisions-as-adrs.md) |
| Q9 | Target language(s) of generated software? | Multiple, via language adapters — [ADR 0003](decisions/0003-multi-language-via-adapters.md) |
