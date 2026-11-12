# Code Structure

How the code of the environment is organised. **Keep this file in sync with `src/`** — update it in the
same commit/PR that adds, moves or removes a module. (AI coding tools are instructed to do this too, see
[`AGENTS.md`](../AGENTS.md).)

> Status: no code yet. Layout from [implementation-plan §3](implementation-plan.md). CI
> (`scripts/check_docs.py`) fails if a package under `src/env/` has no section below.

## Layout

```
src/env/
  orchestrator/   LangGraph graph, state, gates, change planning
  agents/         AgentSpec registry + one module per LLM agent, prompts/*.md
  llm/            LLMClient (lab OpenRouter key, cache, replay modes, token ledger, JSON repair)
  artefacts/      ProjectModel, ModelPatch ops, ID allocation, store, trace graph
  render/         PlantUML renderers, SVG cache, class-diagram parser
  consistency/    rules, drift detection, repair, impact analysis, sync baseline
  adapters/       LanguageAdapter interface; python/ (ast), llm_fallback/
  testing/        test-plan derivation, runner, results, demo mutants
  deploy/         Jinja templates, rendering, verification
  mcp/            MCP server env-tools
  ui/             FastAPI app, templates, static
  cli.py          env run | demo check | demo reset | metrics
tests/            tests of the environment itself, each marked @pytest.mark.req("ENV-xx")
scripts/          repo tooling: docs check, commit lint, changelog, traceability report (+ tests)
showcases/        small-task-cli/, medium-room-booking/, large-departure-board/
```

## Module reference

_One section per package once it exists (heading = the path in backticks, e.g. `src/env/llm`):_

### `src/env/<package>`
- **Purpose:**
- **Main types / functions:**
- **Depends on:**
- **Used by:**
- **Requirements:** ENV-xx (also as `# implements:` in the code)
- **Owner:**
- **Related ADRs:**

## Conventions

- Every agent: a system prompt file, an explicit tool list (least privilege), typed input/output schema, a stopping condition.
- LLM calls only via `llm/` (so we can swap providers and log cost).
- Core modules never import a specific language adapter; they go through the `LanguageAdapter` interface (ADR 0003).
- Generated artefacts are never written outside the showcase's artefact store.
