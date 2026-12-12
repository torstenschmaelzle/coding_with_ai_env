# 0008 — Six LLM agents under a deterministic LangGraph orchestrator, tools via an MCP server

- **Status:** Accepted (2026-11-12)
- **Note:** Amended by [ADR 0035](0035-one-pipeline.md): the agents no longer use tools over MCP; each makes one call and the system runs the checks.
- **Date:** 2026-11-09
- **Deciders:** Torsten, Valeria
- **Discussion:** [2026-11-09 design session](../discussions/2026-11-09-design-session.md) · [implementation plan](../implementation-plan.md)
- **Affects criteria:** C3, C4

## Context

Round 1 proposed 11 agents; the grader warned that one-shot JSON nodes without tools inside a fixed
pipeline look like "a fixed script with prompts" (C4), and that MCP — suggested twice in the brief — was
missing. Capacity is ~20–25 person-days.

## Options considered

1. 11 specialised agents (round 1) — too much tuning effort.
2. One agent with many tools — simplest, but no context isolation, no oracle firewall, weak C4 story.
3. 6 agents defined by role, context, tools and privilege; deterministic nodes for everything checkable; real tool loops via MCP for the agents that need judgement.

## Decision

Option 3. Agents: RequirementsAgent, DesignAgent (tool loop), DesignCritic, CodeAgent, TestAgent (no code
access), FailureAnalyst (tool loop, reads code, only proposes). LLM-assisted single-call functions:
`classify_intent`, `change_seeds`, `deploy_fill`, `drift_match`. Deterministic nodes: rendering, rules,
scaffold, drift, impact, dispatch, test run, deploy verify, commit, gates. Agents never write directly;
`commit_step` applies approved patches. An MCP server `env-tools` (read_element, query_trace, run_checks,
run_tests, locate_symbol) serves the agents and our own development tools. Roster docs and the C4 slide are
generated from `agents/registry.py` and the graph.

## Consequences

- Where the LLM decides control flow: FailureAnalyst classification routing, change-seed → impact skipping layers, tool choice inside loops. Phase order is fixed on purpose (developer control).
- Cut order: DesignCritic LLM part → rules only. TestAgent and FailureAnalyst are never merged.
