# 0010 — UI: FastAPI + Jinja + HTMX + SSE

- **Status:** Accepted (2026-11-12)
- **Date:** 2026-11-09
- **Deciders:** Torsten, Valeria
- **Discussion:** [2026-11-09 design session](../discussions/2026-11-09-design-session.md) · [implementation plan](../implementation-plan.md)
- **Affects criteria:** C3, C5

## Context

The UI must show gates, stream agent progress, render clickable diagrams, support editing and diff
confirmation, and enable one-click trace navigation. Two students, four weeks.

## Options considered

1. Streamlit / Gradio / Chainlit — fast to start, but rerun model fights LangGraph interrupts and click-through navigation.
2. Notebook — fails C3.
3. FastAPI + server-rendered HTMX + SSE, two small JS islands (CodeMirror, trace highlighting).
4. React SPA — most flexible, most effort.

## Decision

Option 3. Every state change goes through `POST /runs/{id}/resume` (LangGraph `Command(resume=…)`); all
other endpoints are read-only or previews. Diagrams are server-rendered SVG with `[[#ID]]` links; diffs are
rendered server-side. Contract in design-session/round2-ux-demo.md §5.

## Consequences

- W1 spike must prove interrupt + resume + SSE end to end, and PlantUML links on sequence messages.
- UI freeze 3 Dec.
