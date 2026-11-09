# 0004 — LLM: DeepSeek V4.1 Flash via OpenRouter (course-provided key)

- **Status:** Accepted (constraint set by the instructors)
- **Date:** 2026-11-09
- **Deciders:** Instructors (Dr. Luca Di Grazia); recorded by Torsten
- **Discussion:** [2026-11-09 kick-off](../discussions/2026-11-09-kickoff.md)
- **Affects criteria:** C3, C4, C6; NFR-03, NFR-04

## Context

The instructors disabled the OpenAI keys handed out for the projects (costs too high) and gave each
group an **OpenRouter** key restricted to **`deepseek/deepseek-v4.1-flash-1017`**, with a **daily budget**.
When the budget is used up, usage continues the next day. The same model may be used with the Codex agent.

## Decision

- All agents of the environment call DeepSeek V4.1 Flash through OpenRouter's OpenAI-compatible API.
- The key is read from the environment variable `OPENROUTER_API_KEY` (local `.env`, never committed).
- The model name and base URL live in configuration, not in code.

## Consequences

- **Budget-aware design becomes a requirement:**
  - cache LLM responses during development and for demo runs (say so in the demo where it applies);
  - keep prompts small: agents get only the artefacts they need, not the whole project;
  - log calls and tokens per run (NFR-04) so we see which agent is expensive;
  - the orchestration must be **resumable** — a run interrupted by the daily limit continues the next day from saved state.
- One model for all agents: the multi-agent argument (C4) rests on roles, tools and prompts, not on model diversity. Explain this in the report.
- Demo risk: hitting the daily limit on demo day. Mitigation: don't develop on demo day, keep cached runs, recorded fallback video. Ask instructors whether a local fallback model (e.g. Ollama, as in the course example) is acceptable (→ open question).
- The key is shared by the group; if it leaks (e.g. committed by accident), tell the instructors immediately.
