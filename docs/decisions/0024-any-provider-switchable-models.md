# 0024 — Any API key: OpenRouter, Anthropic or OpenAI, models switchable at run time

- **Status:** Proposed
- **Date:** 2026-12-02
- **Deciders:** Torsten, Valeria (to confirm)
- **Discussion:** [2026-12-01 W4 plan](../discussions/2026-12-01-w4-plan.md)
- **Affects criteria:** C3, C4, C6; NFR-03, NFR-04; extends [ADR 0004](0004-llm-deepseek-via-openrouter.md),
  [ADR 0009](0009-llm-client-cache-and-budget.md), [ADR 0021](0021-cost-per-phase-and-ticket.md)

## Context

ADR 0004 fixed one model (DeepSeek V4.1 Flash via the lab's OpenRouter key). Torsten wants the environment to work
with whatever key is set — Anthropic, OpenAI or OpenRouter — and to switch models while working, to compare a
stronger model with the lab model. Other groups did this too (Wingman: `provider:model` fallback chains over five
providers; ACE: Claude models per phase).

## Options considered

1. **OpenRouter only, other models through OpenRouter** — no code, but needs an OpenRouter account even for an
   Anthropic or OpenAI key (bring-your-own-key there).
2. **One OpenAI-compatible client for everything** — Anthropic offers a compatibility endpoint, but tools, thinking
   and caching work best (and are documented) through its own Messages API and SDK.
3. **A transport per provider behind the existing client** — OpenRouter and OpenAI share the chat-completions
   transport (OpenAI without `temperature`, with `reasoning_effort`); Anthropic gets a transport on its official SDK.

## Decision

Option 3.

- A model is `provider:model` (`anthropic:claude-opus-5-5`, `openai:gpt-5`); a plain name is OpenRouter, so the lab
  model keeps its name and the recorded demo cache stays valid.
- Keys: `OPENROUTER_API_KEY`, `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`. Without `LLM_MODEL` the first provider with a key
  decides, the lab key first (ADR 0004 stays the default). Defaults: lab model, Claude Opus 5.5, GPT-5.
- The UI header lists the catalogued models of every provider with a key and switches all following calls; a model
  without a key is refused.
- Anthropic transport: system prompt as `system`, the tool results of a round as one user message, the round's
  content blocks (thinking + `tool_use`) sent back unchanged, `reasoning` → `output_config.effort`, no `temperature`,
  JSON asked for in the system prompt, the system prompt cached; a refusal is an error.
- The ledger records the model of every call; cost is priced per model (a run that switched is priced right; calls
  recorded before this change count as the lab model).

## Consequences

- One click compares the lab model with Claude or GPT on the same project; the cost per phase shows the difference.
- The lab key stays the default: the demo and its cache are unchanged unless someone switches.
- Cache keys include the model: a switched model never replays another model's answers.
- Catalogue prices are list prices on 2026-12-02 (`providers.py`); an unknown model uses `LLM_PRICE_IN/OUT`.
- A switch applies to every run of the server, not per run.
- New dependency: `anthropic` (official SDK).
