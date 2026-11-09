# Architecture Decision Records (ADRs)

Every decision that shapes the environment — stack, agent layout, artefact format, sync strategy, UI —
gets a short ADR. ADRs are what we cite in the report ("design choices and changes of direction") and
what C4 graders look for.

## Rules

- One file per decision: `NNNN-short-title.md`, copied from [`0000-template.md`](0000-template.md).
- Status: `Proposed` → `Accepted` (both of us agree) → optionally `Superseded by NNNN` / `Rejected`.
- **Never rewrite an accepted ADR.** If we change our mind, write a new ADR that supersedes it — the change of direction is report material.
- Link the discussion log entry where the decision was made.
- Keep it short: context, options, decision, consequences. Half a page is ideal.

## Index

| # | Title | Status | Date |
|---|---|---|---|
| [0001](0001-record-decisions-as-adrs.md) | Record design decisions as ADRs, discussions as dated logs | Accepted | 2026-11-09 |
| [0002](0002-docs-as-code-markdown-mermaid.md) | Docs as code: Markdown + Mermaid in the repo | Proposed | 2026-11-09 |
| [0003](0003-multi-language-via-adapters.md) | Support multiple target languages via language adapters | Accepted | 2026-11-09 |
| [0004](0004-llm-deepseek-via-openrouter.md) | LLM: DeepSeek V4.1 Flash via OpenRouter (course-provided key) | Accepted | 2026-11-09 |
| [0005](0005-python-and-langgraph.md) | Python + LangGraph for the environment | Accepted | 2026-11-09 |
| [0006](0006-design-model-as-source-of-truth.md) | Design model as source of truth; PlantUML rendered and round-trip editable | Accepted | 2026-11-09 |
