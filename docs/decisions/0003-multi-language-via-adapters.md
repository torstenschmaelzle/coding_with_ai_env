# 0003 — Support multiple target languages via language adapters

- **Status:** Accepted
- **Date:** 2026-11-09
- **Deciders:** Torsten
- **Discussion:** [2026-11-09 kick-off](../discussions/2026-11-09-kickoff.md) (Q9)
- **Affects criteria:** C2, C5, C6, C7

## Context

The environment should be able to develop software in more than one language, not only Python.
At the same time, drift detection (P7/C2) and design-to-code tracing (C5) need a reliable view of
the code's structure, which an LLM alone cannot guarantee.

## Options considered

1. **Python only** — one AST parser, simplest; but limits the environment and the showcases.
2. **Multi-language, LLM-only analysis** — easy to add languages; drift detection becomes a guess.
3. **Multi-language via language adapters** — core stays language-agnostic; each language plugs in through one interface; parsing via tree-sitter; LLM fallback for unsupported languages.

## Decision

Option 3. Every language-specific operation goes through a `LanguageAdapter` interface:

- `extract_structure(code)` → neutral model (classes, attributes, methods, calls) for diffing against the UML
- `run_tests()` → common test-result format
- `scaffold()` / `deploy_template()` → project layout and deployment base

Parsing uses **tree-sitter** (one library, grammars for many languages). Languages without an adapter
use LLM-based structure extraction, flagged as lower confidence in the UI.

## Consequences

- The core (orchestrator, agents, artefact store, consistency checks) must never import language-specific code directly.
- First adapter: Python. At least one more adapter (TypeScript or Java) before the showcases — the large showcase should use it.
- Report material: deterministic (adapter) vs. LLM-fallback drift detection on the same change.
- Risk: adapter work eats time; mitigated by keeping the interface small.
