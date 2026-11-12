# 0009 — LLM client with cache, replay modes, token ledger and budget-exhausted gate

- **Status:** Accepted (2026-11-12)
- **Date:** 2026-11-09
- **Deciders:** Torsten, Valeria
- **Discussion:** [2026-11-09 design session](../discussions/2026-11-09-design-session.md) · [implementation plan](../implementation-plan.md)
- **Affects criteria:** C3, C6, presentation honesty

## Context

DeepSeek via OpenRouter has a daily budget (ADR 0004). Development, showcase runs and the demo must not
burn it, and runs must survive the limit. The demo must be honest about what is cached.

## Options considered

1. Call the API directly everywhere — simple, burns budget, fragile demo.
2. Central `LLMClient` with response cache, modes and a ledger.

## Decision

Option 2. `LLMClient.call(agent, template, slices, schema)`, temperature 0; SQLite cache keyed on
sha256(model, agent, template version, schema version, canonical messages); modes
`live | record | replay | replay-strict` (strict: cache miss = error, never silently live); token ledger per
agent/phase; JSON repair call (max 2) on validation errors; `BudgetExhausted` → gate with
`reason=budget_exhausted`, run resumes from the checkpoint next day. Artefacts carry a provenance badge
LIVE / REPLAY / EDITED.

## Consequences

- The ledger feeds the small/medium/large cost table (C6, report).
- Demo rule: requirement-change propagation runs live; only initial design generation and code bodies may be replayed, and we say so.
