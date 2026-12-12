# 0018 — env-tools: read-only tools by ID, granted per agent step, with a layered stop for the tool loop

- **Status:** Superseded by [ADR 0035](0035-one-pipeline.md) (2026-12-10): no agent calls tools any more;
  each agent makes one call and the system runs every check. The MCP server stays for Claude Code (`env mcp`).
- **Date:** 2026-12-01
- **Deciders:** Torsten, Valeria (to confirm)
- **Discussion:** [2026-12-01 W4 plan](../discussions/2026-12-01-w4-plan.md)
- **Affects criteria:** C4 (agent architecture), C7; NFR-01, NFR-02, NFR-04; implements the tool part of
  [ADR 0008](0008-agent-roster-and-orchestration.md)

## Context

ADR 0008 decided "tools via an MCP server `env-tools`" (`read_element`, `query_trace`, `run_checks`, `run_tests`,
`locate_symbol`) and warned that without tools the pipeline reads as "a fixed script with prompts" (C4). The brief's
agent lecture defines an agent as instructions + tools + memory + loop, with a defined stopping condition. Until now
no agent had a tool: every call got a curated slice of the model and answered once.

Curated slices stay right for the generation steps (code per class, tests per requirement, design per view): the
orchestrator knows exactly what they need, the slice is reproducible, and a tool round is one more sequential model
call. They are wrong for steps that must *find* their context: a failure can sit anywhere along the trace, a change
can reach any element.

Measured on 1 Dec (Q27): DeepSeek V4.1 Flash via OpenRouter **ignores tools when JSON mode is on** (it writes the
tool arguments as its answer); without JSON mode it calls them, several in parallel in one round. A structured answer
with JSON mode and no tools after a tool conversation works.

## Options considered

1. **Tools for every agent** — uniform, but generation gets slower and less reproducible for no gain.
2. **Self-check tools only** (the model calls a checker on its own draft) — the model may skip the call; our checks
   already run deterministically after every answer.
3. **Lookup tools for the steps that must find their context, by ID, read-only** — small surface, uses functions
   we already have, fits the stable-ID model.

## Decision

Option 3.

**Eleven read-only tools** (`src/env/tools/`), each a thin wrapper over an existing function, returning short text
that cites IDs; errors come back as text, nothing is ever written:

| Tool | Answers | Built on |
|---|---|---|
| `read_element(id)` | fields, status, what it depends on, what depends on it, which ticket marks it | model, `dependents` |
| `read_view(view)` | every element of one design view | `VIEW_KINDS` |
| `search_model(text, kinds)` | IDs by words (tools address by ID, so the model needs a way to find them) | model |
| `query_trace(id, why/affects)` | up to the requirements, answers and tickets an element comes from / everything downstream | `owners`, `impact_closure` |
| `what_if(ids)` | impact preview of a change, nothing changed | `impact_closure` |
| `locate_symbol(ref)` | design ID → traced source; file → its symbols with IDs; `file:line` or name → design element and why | `extract_structure` |
| `run_checks(scope)` | open consistency findings and drift | `rules.check`, `detect_drift` |
| `test_results(requirement)` | its tests and their outcome in the last run | junit report |
| `run_output(p6/tests)` | the end of the last run check / test output | orchestrator state |
| `history(id)` | the approved gate commits that touched it | git log of the project, `Elements:` trailer |
| `tickets(state)` | tickets with state and marks | model |

Agents never list or read arbitrary files; they ask about an ID and get exactly what is traced to it. No tool runs
tests or code: running stays a deterministic orchestrator step (a deliberate tightening of ADR 0008's `run_tests`).

**Granted per step** in `agents/registry.py` (`AgentSpec.steps`), the single source the architecture docs come from:
FailureAnalyst `analyse` (locate_symbol, read_element, test_results, run_output, history, query_trace);
RequirementsAgent `assess` (search_model, read_element, query_trace, what_if, tickets); DesignAgent `assess`
(read_view, read_element, query_trace, what_if, run_checks, tickets). Generation steps and the CodeAgent and
TestAgent get none. The registry now lists all five agents.

**The tool loop** (`LLMClient.call(..., tools, max_rounds)`): tool rounds without JSON mode, then one structured
answer without tools (or none, if the model already answered with valid JSON). It stops in layers, as agent
frameworks do (the industry defaults are 10–25 turns: LangGraph `recursion_limit` 25, OpenAI Agents SDK `max_turns`
10):

1. **The model answers** without calling a tool — the normal end.
2. **Round cap per step**, default 8 (a safety net; the model is told its budget).
3. **Token budget** per call, 60k tokens of tool rounds (`LLMConfig.tool_token_budget`).
4. **Time limit** per call, 120 s (`tool_timeout`).
5. **Repetition:** a repeated call is answered with "you already called this; unchanged", the third identical call
   ends the loop (`stop = stuck`).

A cut never fails the step: it withdraws the tools and asks for the answer. Only an invalid final answer goes to the
existing `llm_error` gate. Tool rounds are cached like any call, so replay and `replay-strict` cover them. Each step
logs its tool calls, rounds and stop reason (`kind = tool_calls`).

## Consequences

- C4: three agent steps now run a real loop with tools and a defined stop; the registry shows who may call what.
- Measured live (1 Dec, FailureAnalyst on the room-booking project with a real 2 h 30 min bug): 7 and 5 rounds,
  17k and 11k tokens, stopped by answering, correct file and fix both times. On a project without a bug it searched
  until the cap (8 rounds) — the cap is what ends a hopeless search.
- Prompt-level change: the model is told its round budget; cache keys of the three steps change, so demo caches
  must be recorded again (W4 #7).
- The agents' calls go over MCP since [ADR 0019](0019-agents-use-env-tools-over-mcp.md); the P3 critique is the next
  user of `read_view`, `run_checks`, `what_if`.
- We would revisit this if steps regularly end on the cap or the token budget (the log shows it), or if a stronger
  model makes curated slices unnecessary for the analysis steps.
