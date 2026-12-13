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
| [0002](0002-docs-as-code-markdown-mermaid.md) | Docs as code: Markdown + Mermaid in the repo | Accepted | 2026-11-09 |
| [0003](0003-multi-language-via-adapters.md) | Support multiple target languages via language adapters | Accepted | 2026-11-09 |
| [0004](0004-llm-deepseek-via-openrouter.md) | LLM: DeepSeek V4.1 Flash via OpenRouter (course-provided key) | Accepted | 2026-11-09 |
| [0005](0005-python-and-langgraph.md) | Python + LangGraph for the environment | Accepted | 2026-11-09 |
| [0006](0006-design-model-as-source-of-truth.md) | Design model as source of truth; PlantUML rendered and round-trip editable | Accepted | 2026-11-09 |
| [0007](0007-python-ast-tree-sitter-for-others.md) | Language analysis: Python via `ast`, other languages via tree-sitter or LLM fallback (amends 0003) | Accepted | 2026-11-09 |
| [0008](0008-agent-roster-and-orchestration.md) | Six LLM agents under a deterministic LangGraph orchestrator, tools via an MCP server | Accepted | 2026-11-09 |
| [0009](0009-llm-client-cache-and-budget.md) | LLM client with cache, replay modes, token ledger and budget-exhausted gate | Accepted | 2026-11-09 |
| [0010](0010-ui-fastapi-htmx-sse.md) | UI: FastAPI + Jinja + HTMX + SSE | Accepted | 2026-11-09 |
| [0011](0011-showcase-projects.md) | Showcases: Task CLI, HSG room booking (live demo), St. Gallen departure board | Accepted | 2026-11-09 |
| [0012](0012-documentation-and-attribution-workflow.md) | Documentation and attribution workflow: branches, PRs, commit trailers, generated changelog | Accepted | 2026-11-12 |
| [0013](0013-agent-output-contract.md) | Agent output contract: domain-shaped drafts, code builds the patch, revisions are deltas | Proposed | 2026-11-15 |
| [0014](0014-review-queue-and-change-propagation.md) | Review one artefact at a time; changes propagate through the trace graph | Accepted | 2026-11-19 |
| [0015](0015-working-deployment-tickets-and-reproduce-first.md) | Only a working app is deployed; maintenance runs on tickets; bugs are reproduced first | Accepted | 2026-11-19 |
| [0016](0016-change-sets.md) | Change sets: assess a change, mark its full impact, review only what it touched (amends 0014, 0015) | Accepted | 2026-11-20 |
| [0017](0017-design-change-sets-and-consistency-pass.md) | A design change keeps the whole design consistent; the consistency pass reviews every view | Accepted | 2026-11-20 |
| [0018](0018-env-tools-and-tool-loop.md) | env-tools: read-only tools by ID, granted per agent step, layered stop for the tool loop (implements 0008's tools) | Superseded by 0035 | 2026-12-01 |
| [0019](0019-agents-use-env-tools-over-mcp.md) | Agents reach env-tools over MCP: one server per agent step, serving only its tools, without the API key | Superseded by 0035 | 2026-12-01 |
| [0020](0020-p3-design-critique.md) | P3 design critique: findings the developer ticks become a design change set | Proposed | 2026-12-01 |
| [0021](0021-cost-per-phase-and-ticket.md) | Cost per phase and per ticket: the ledger books every call to its run and ticket | Proposed | 2026-12-01 |
| [0022](0022-test-strength-by-seeded-faults.md) | Test strength per requirement: faults seeded automatically into the code a requirement traces to | Proposed | 2026-12-01 |
| [0023](0023-undo-a-change-set.md) | Undo a change set: back to the commit before the ticket, as a new commit | Proposed | 2026-12-02 |
| [0024](0024-any-provider-switchable-models.md) | Any API key: OpenRouter, Anthropic or OpenAI, models switchable at run time | Proposed | 2026-12-02 |
| [0025](0025-test-plan-from-requirements-and-design.md) | Test plan from requirements and design: boundary, negative, unit, scenario and system cases | Proposed | 2026-12-02 |
| [0026](0026-repair-until-green.md) | Repair until green: P5 and P6 repair on their own, several files per round, with stopping conditions (amends 0015) | Proposed | 2026-12-02 |
| [0027](0027-agent-reconciles-conflicts-first.md) | The agent reconciles a requirement conflict first; the developer reviews before → after, with undo (amends 0014) | Proposed | 2026-12-03 |
| [0028](0028-one-repair-agent-with-workspace-tools.md) | One RepairAgent that reads, changes and runs the tests; wrong tests only set aside as a proposal; reasoning per agent (amends 0015, 0018, 0026) | Superseded by 0035 | 2026-12-05 |
| [0029](0029-model-and-effort-per-step.md) | Model and reasoning effort per step: Opus for design, critique and repair, Sonnet for code, requirements and tests, Haiku for checks (amends 0024, 0028) | Proposed | 2026-12-05 |
| [0030](0030-ask-for-a-change-in-every-phase.md) | Ask for a change in every phase; the ChangeAnalyst decides where it starts, the impact analysis what it affects (amends 0014, 0016) | Proposed | 2026-12-05 |
| [0031](0031-code-agent-writes-whole-files.md) | The CodeAgent writes whole class files; the parser holds them to the design (amends 0013) | Proposed | 2026-12-05 |
| [0032](0032-web-api-routes-in-the-design.md) | The web API is designed: every controller operation carries its route, checked in P2 and after P4 | Proposed | 2026-12-05 |
| [0033](0033-lean-pipeline.md) | Lean pipeline: one call per design step, findings inform, every loop ends after one attempt | Proposed | 2026-12-05 |
| [0034](0034-one-call-code-tests-repair.md) | One call each for the code, the tests and every repair; a few tests per requirement | Proposed | 2026-12-06 |
| [0035](0035-one-pipeline.md) | One pipeline: one call per agent, checks run by the system, tickets triaged and sent upstream (supersedes 0033, 0034) | Proposed | 2026-12-06 |
| [0036](0036-verified-repair-and-tickets.md) | Verified repair, a seeded-fault loop and tickets that run without a rewind (amends 0022, 0026, 0035) | Proposed | 2026-12-11 |
| [0037](0037-three-rounds-and-one-test-per-criterion.md) | Every loop runs three rounds; one test per acceptance criterion (amends 0025, 0026, 0035, 0036) | Proposed | 2026-12-12 |
| [0038](0038-relaxed-commit-lint.md) | Relaxed commit lint: format and AI-tool record are errors, style rules are warnings (amends 0012) | Proposed | 2026-12-13 |
