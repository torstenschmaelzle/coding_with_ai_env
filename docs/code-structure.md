# Code Structure

How the code of the environment is organised. **Keep this file in sync with `src/`** — update it in the
same commit/PR that adds, moves or removes a module. (AI coding tools are instructed to do this too, see
[`AGENTS.md`](../AGENTS.md).)

> Status: no code yet. **Planned layout: [implementation-plan §3](implementation-plan.md)** (supersedes the sketch below).

## Proposed layout (assuming Python)

```
src/
  env/
    orchestrator/      # phase state machine, approval gates, routing
    agents/            # one module per agent: prompt, tools, input/output schema
    artefacts/         # artefact store, IDs, trace model, persistence
    consistency/       # diagram parser, structure diff, impact analysis (language-agnostic)
    adapters/          # language adapters (ADR 0003): python/, typescript|java/ — tree-sitter based
    tools/             # MCP servers / tool wrappers (render UML, run tests, docker, files)
    llm/               # provider abstraction, fallback, cost/budget tracking
    ui/                # web UI (backend routes + static frontend)
  tests/               # tests of the environment itself
showcases/
  small/  medium/  large/   # each: generated artefacts + run log + maintenance change
```

## Module reference

_One section per module once it exists:_

### `module/path`
- **Purpose:**
- **Main types / functions:**
- **Depends on:**
- **Used by:**
- **Related ADRs:**

## Conventions

- Every agent: a system prompt file, an explicit tool list (least privilege), typed input/output schema, a stopping condition.
- LLM calls only via `llm/` (so we can swap providers and log cost).
- Core modules never import a specific language adapter; they go through the `LanguageAdapter` interface (ADR 0003).
- Generated artefacts are never written outside the showcase's artefact store.
