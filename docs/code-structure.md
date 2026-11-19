# Code Structure

How the code of the environment is organised. **Keep this file in sync with `src/`** — update it in the
same commit/PR that adds, moves or removes a module. (AI coding tools are instructed to do this too, see
[`AGENTS.md`](../AGENTS.md).)

> Status: W1 in progress — `src/env/artefacts` exists. Layout from [implementation-plan §3](implementation-plan.md). CI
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

### `src/env/artefacts`
- **Purpose:** the project model (schema v0) — single source of truth per project; IDs; patch application; validation; storage + approval commits.
- **Main types / functions:** `model.py` `ProjectModel` + element classes, `KINDS`/`NESTED_KINDS` (kind → collection, ID prefix) · `ids.py` `IdAllocator`, `is_id`, `is_handle` · `ops.py` `ModelOp`, `ModelPatch`, `apply_patch() -> PatchResult` (pure), `PatchError` · `validate.py` `validate() -> list[Finding]` (dangling references) · `store.py` `ArtefactStore` (`init`, `load`, `save`, `preview`, `apply`, `undo`, `commit(gate, ids)`, `reset`).
- **Files it owns per project:** `model/model.json` (sorted, 2-space indent), `model/patches/NNNN-<phase>-<agent>.json` (append-only log with resolved handles).
- **Depends on:** pydantic; `git` on PATH.
- **Used by:** everything (agents produce `ModelPatch`, renderers read `ProjectModel`, orchestrator calls `apply`/`commit`).
- **Requirements:** ENV-02, ENV-06, ENV-12, ENV-24, NFR-05
- **Owner:** Valeria (plan §5); v0 drafted by Torsten with Claude Code
- **Related ADRs:** [0006](decisions/0006-design-model-as-source-of-truth.md), [0003](decisions/0003-multi-language-via-adapters.md)
- **Schema notes v0:** ID prefixes from plan §1 plus `TRM DAS STA TRN PAR AN CPA DEV` for nested/omitted kinds; sequence `alt` fragments are flat (`Message.alt_group`/`alt_guard`); test-case IDs `TST-` (plan §1 wins over round-2 `TC-`). Freeze on 2026-11-20.

## Conventions

- Every agent: a system prompt file, an explicit tool list (least privilege), typed input/output schema, a stopping condition.
- LLM calls only via `llm/` (so we can swap providers and log cost).
- Core modules never import a specific language adapter; they go through the `LanguageAdapter` interface (ADR 0003).
- Generated artefacts are never written outside the showcase's artefact store.
