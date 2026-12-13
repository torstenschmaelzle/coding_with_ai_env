# 0019 — Agents reach env-tools over MCP: one server process per agent step, serving only its tools

- **Status:** Superseded by [ADR 0035](0035-one-pipeline.md) (2026-12-10): no agent calls tools any more;
  each agent makes one call and the system runs every check. The MCP server stays for Claude Code (`env mcp`).
- **Date:** 2026-12-01
- **Deciders:** Torsten, Valeria (to confirm)
- **Discussion:** [2026-12-01 W4 plan](../discussions/2026-12-01-w4-plan.md)
- **Affects criteria:** C4 (agent architecture, MCP); NFR-01, NFR-02; completes the tool part of
  [ADR 0008](0008-agent-roster-and-orchestration.md) on top of [ADR 0018](0018-env-tools-and-tool-loop.md)

## Context

ADR 0008: "An MCP server `env-tools` … serves the agents and our own development tools". The brief's agent lecture:
"use MCP for tools". ADR 0018 built the tools and the loop, but the agents called the tool functions in-process — the
tools existed, MCP did not. The first consumer of the tools is our own agents, not a developer's Claude session.

## Options considered

1. **Keep in-process calls, add an MCP server only for external clients** — least code, but our agents would not use
   MCP at all; the protocol would be a side door.
2. **Agents call the tools over MCP, one long-lived server per run** — fewer process starts, but one server would have
   to serve the union of all steps' tools, so a step's grant would only be enforced on the client side.
3. **Agents call the tools over MCP, one server per agent step, started with exactly that step's tools** — a process
   start per step (tens of milliseconds next to model calls of seconds), and the grant is enforced twice.

## Decision

Option 3.

- **Server** (`src/env/mcp/server.py`, `python -m env.mcp` / `env mcp`): official MCP Python SDK 1.x, low-level
  `Server`, stdio. Started for one project with a fixed tool list (`--tools`) and the last run output the orchestrator
  holds (`--run-output`, a temporary JSON file). It serves exactly those tools — `list_tools` shows nothing else and
  `call_tool` refuses anything else — and only reads the project.
- **Client** (`Toolbox(backend="mcp")`, `src/env/tools/box.py`): the registry's `toolbox(agent, step, ctx)` returns an
  MCP toolbox by default. It starts the server lazily when the tool loop first needs it, checks that the server lists
  exactly the granted tools (same schemas, so cache keys do not change), sends every call over MCP and stops the
  server when the tool rounds end (`LLMClient` closes it before the structured answer). The SDK is asynchronous and its
  stdio client must be opened and closed in one task, so one coroutine owns the session on a private event loop in a
  background thread; synchronous code hands calls to it.
- **No secrets in the tool process:** the server is started with the SDK's default environment (`HOME`, `LOGNAME`,
  `PATH`, `SHELL`, `TERM`, `USER`), so the OpenRouter key never reaches it (tested).
- **Permission twice:** the Toolbox refuses a tool outside the grant before anything is sent; the server refuses it
  again. Repeated-call notice and stuck detection stay in the Toolbox, in front of the transport.
- **Fallback:** `ENV_TOOLS=inprocess` calls the same functions directly; tests that construct a Toolbox themselves use
  it. Tests through the registry (the FailureAnalyst test) run the real MCP server.
- **External clients** get the same server with all eleven tools: `env mcp --project .env-home/projects/<run-id>`
  (README, "env-tools over MCP").
- Dependency: `mcp>=1.30,<2` (2.x is a new major line; we pin to the API we tested).

## Consequences

- C4: the agents' tool use now goes through MCP, as ADR 0008 and the brief intended; the architecture diagram can show
  "agent step → MCP → env-tools (read-only, no key)".
- Measured live (1 Dec, FailureAnalyst, room booking with a real 2 h 30 min bug) over MCP: correct file and fix;
  8 rounds (cap) in this run, after 7 and 5 rounds in-process — the number of rounds varies between runs of the same
  task, the cap bounds it. Server start and handshake are not noticeable next to the model calls.
- One more process per tool-using step; a crashed or hanging server turns into a text the model sees
  ("the env-tools server is not running"), not an exception, so the loop and the gate logic are unchanged.
- We would revisit option 2 if process starts ever became noticeable (many short tool steps in a row).
