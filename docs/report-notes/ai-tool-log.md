# AI Tool Log (building the environment)

Report question: *"Which AI tools did you use to build the environment itself, in which interaction mode
(prompting, code completion, agentic coding), and for which tasks were they effective?"*

Every commit also carries an `AI-Tool:` trailer, so [`changelog.md`](../changelog.md) counts commits per tool
automatically. This log adds what the trailer can't: *how well* it worked and what we had to fix.

| Date | Who | Tool | Mode | Task | Worked? | PR / commit | Notes |
|---|---|---|---|---|---|---|---|
| 2026-11-09 | Torsten | Claude (chat + workspace) | prompting / agentic | Analysed assignment + lectures, scaffolded repo and docs structure | yes | — (pre-convention) | Kick-off discussion → [log](../discussions/2026-11-09-kickoff.md) |
| 2026-11-09 | Torsten | Claude (chat + workspace) | agentic | Drafted environment requirements v0.1, traceability matrix, roadmap, demo plan, docs CI check | yes, needs our review | — (pre-convention) | Requirements derived from the PDF — check priorities together |
| 2026-11-09 | Torsten | Claude + 6 sub-agents | agentic (multi-agent design session) | Design proposals per area, cross-reviews, grader red-team → implementation plan | yes | — (pre-convention) | Grader caught over-scope (60–80 vs 20–25 person-days), missing MCP, replay-heavy demo → [log](../discussions/2026-11-09-design-session.md) |
| 2026-11-12 | Torsten | Claude Code (desktop) | agentic | Reviewed plan against the PDF; built documentation workflow (CONTRIBUTING, commit lint, changelog + trace generators, CI, ADR 0012) | yes, needs Valeria's review | branch `docs/documentation-workflow` | Found the conventions of ADR 0001 unenforced → [log](../discussions/2026-11-12-documentation-workflow.md) |
| 2026-11-12 | Torsten | Claude Code (desktop) | agentic | W1: artefact schema v0 + store, LLMClient (cache modes, ledger, JSON repair, key check), TDD | yes — tests caught 1 wrong test (token limit) and 1 real gap (missing key crashed instead of explaining) | PR #2, PR #3 | Model written from plan §1/§2.2; Valeria owns the model and should review the schema before the 20 Nov freeze |
| 2026-11-12 | Torsten | Claude Code (desktop) | agentic | W1: RequirementsAgent, P1 LangGraph graph with gates + SqliteSaver, run manager, FastAPI/HTMX/SSE UI, CLI; checked in the built-in browser incl. server restart | yes — 3 own test expectations were wrong (event order, token limit), code bugs caught by tests before the browser check | PR #4 | Browser check found 2 cosmetic gaps (stepper / token count refresh) → W2 |
| 2026-11-12 | Torsten | Claude Code (desktop) | agentic | Spike C (PlantUML links in SVG) + use case/class renderers, golden tests, CI with Java | yes — real-render tests and a visual check caught 3 PlantUML traps the golden files alone would have missed (stray IDs, dropped `{static}`, NPE) | PR #5 | Golden files only prove the text is stable; checking the rendered SVG's visible text was what found the bugs |
| 2026-11-15 | Torsten | Claude Code (cloud) | agentic | Reviewed W1 PRs #2–#5; found the approve-then-crash bug in P1, added retries, `env run`, Spike B script, ADR 0013 | yes | `feat/w1-hardening`, `design/adr-0013-agent-output-contract` | Could not run live calls: OpenRouter blocked from the cloud sandbox, so Spike B is a script for a laptop |
