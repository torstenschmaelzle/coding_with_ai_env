# 0005 — Python + LangGraph for the environment

- **Status:** Accepted
- **Date:** 2026-11-09
- **Deciders:** Torsten (Valeria to confirm)
- **Discussion:** [2026-11-09 kick-off](../discussions/2026-11-09-kickoff.md) (Q2, Q3)
- **Affects criteria:** C3, C4; NFR-01, NFR-06

## Context

We need a language and an orchestration approach. The brief allows any framework or our own
orchestration; C4 grades whether the system is genuinely multi-agent and how well it is explained.
The LLM has a daily budget (ADR 0004), so runs must survive interruption.

## Options considered

1. **Python + LangGraph** — built-in checkpointing (resume a run the next day), `interrupt` for approval
   gates, graph export as a diagram, works with OpenAI-compatible endpoints (OpenRouter).
2. **Python + own state machine and agent loop** (like the course's `multi_agent.py`) — fully transparent,
   but persistence, interrupts and tracing would be rebuilt by us.
3. **TypeScript** — fine for UI, weaker for code analysis and testing tooling we need (pytest, tree-sitter bindings are available in both).

## Decision

Option 1: **Python** for the environment, **LangGraph** for orchestration.

## Consequences

- The graph stays explicit: one node per agent, conditional edges for routing; avoid opaque prebuilt agents so the architecture is explainable (C4) and the graph diagram is meaningful.
- Approval gates = `interrupt`; state persisted with a SQLite checkpointer per showcase run.
- Agents still need real tool loops and dynamic routing (critic loop, test-fix loop, change routing) — a linear graph would look like "a fixed script with a few prompts".
- Learning curve for LangGraph in W1; keep a minimal spike before building on it.
