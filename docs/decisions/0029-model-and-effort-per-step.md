# 0029 — Model and reasoning effort per step: Opus where a mistake costs most, Haiku where it costs nothing

- **Status:** Proposed
- **Amends:** [ADR 0024](0024-any-provider-switchable-models.md) (one model for every call), [ADR 0028](0028-one-repair-agent-with-workspace-tools.md) §5 (effort per agent)
- **Date:** 2026-12-05
- **Deciders:** Torsten, Valeria (to confirm)
- **Affects criteria:** C6; NFR-03, NFR-04

## Context

Every call used the one selected model at one effort. Live runs showed where that hurts: with DeepSeek Flash the
CR-001 repair stalled at 7 failing tests, with Sonnet one round fixed them; the design, from which code and tests
are generated, multiplies its mistakes; a conflict check between two requirements or a JSON-format repair needs no
large model at all. Tokens are not the constraint for the demo; quality and time are.

## Decision

A profile **"Claude, tiered"** (`anthropic:tiered`, the default when an Anthropic key is set; selectable in the UI
model menu) routes each call by agent and step (`env/llm/providers.py: TIERS`):

| Step | Model | Effort | Why |
|---|---|---|---|
| Design (6 views), design critique | Opus 5.5 | high | everything is generated from the design; judgement over the whole |
| Repair (RepairAgent) | Opus 5.5 | high | diagnosis across many files: the costliest mistakes |
| Code generation | Sonnet 5.5 | high | much code; fast and good enough with thinking |
| Requirements, tests | Sonnet 5.5 | medium | understanding the developer; following the criteria |
| Requirement conflict check, JSON repair | Haiku 5.5 | — | short comparisons and syntax: many calls, no judgement |

**"DeepSeek, tiered"** (`openrouter:tiered`, the default with the course's lab key) applies the same idea where
only one model is allowed (ADR 0004): every call goes to DeepSeek V4.1 Flash, and the reasoning effort follows the
step — high for design, critique, code, repair and the ChangeAnalyst; medium for requirements and tests; low for the
requirement conflict check and JSON repairs (`DEEPSEEK_EFFORT`).

The ledger records the model that answered each call, so cost per phase and ticket stays exact. "DeepSeek (lab
key)" still runs everything on DeepSeek. The Anthropic output limit is 32k tokens per call (explicit 15-minute
timeout, which the SDK requires for long non-streamed answers).

## Consequences

- A tiered run costs more than DeepSeek (Opus is the largest share) and the Opus steps take longer.
- The cache key holds the routed model and effort: switching profile never replays the other profile's answers.

## Tests

`tests/llm/test_tiers.py` (routing table, wire names, no effort for Haiku, the ledger's model per call),
`tests/llm/test_providers.py` (the tiered profile is the Anthropic default).
