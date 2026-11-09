# 0007 — Language analysis: Python via `ast`, other languages via tree-sitter or LLM fallback (amends 0003)

- **Status:** Proposed
- **Date:** 2026-11-09
- **Deciders:** Torsten, Valeria (to confirm)
- **Discussion:** [2026-11-09 design session](../discussions/2026-11-09-design-session.md) · [implementation plan](../implementation-plan.md)
- **Affects criteria:** C2, C6

## Context

ADR 0003 named tree-sitter for all languages. For Python, the standard-library `ast` module gives exact
classes, signatures, decorators and calls with zero dependencies and better fidelity. The design session
(consistency + orchestration cross-reviews) proposed an amendment; the grader proposed limiting to Python only.

## Options considered

1. tree-sitter for everything (ADR 0003 as written) — uniform, but weaker Python fidelity and more work.
2. `ast` for Python, tree-sitter for a second language, LLM-fallback adapter for anything else.
3. Python only — cheapest, but drops the multi-language goal.

## Decision

Option 2. The `LanguageAdapter` interface from ADR 0003 stays. Python adapter uses `ast` (W2). An
**LLM-fallback adapter** (structure extracted by the LLM, findings marked low confidence) gives
multi-language support early (W4, used for the TypeScript live-board frontend of the large showcase). A
tree-sitter TypeScript adapter is a stretch goal.

## Consequences

- ADR 0003's "tree-sitter" wording is amended by this ADR; its interface decision stands.
- Report: compare deterministic (ast) vs LLM-fallback drift detection on the same kind of edit.
