# AI-Assisted Software Engineering Environment

Group project for **Coding with AI** (HSG, WS 2026, Prof. Dr. Guido Salvaneschi / Dr. Luca Di Grazia).

A multi-agent, LLM-based environment that accompanies a developer through a whole software project:
requirements → UML design → design refinement → code → tests → deployment → maintenance,
with the developer approving every step and all artefacts kept consistent under change.

> Status: **design done, build starts W1** (2026-11-09). Stack: Python, LangGraph, DeepSeek V4.1 Flash via
> OpenRouter, FastAPI + HTMX, PlantUML. See [`docs/implementation-plan.md`](docs/implementation-plan.md).

## Repository map

| Path | What lives there |
|---|---|
| [`docs/README.md`](docs/README.md) | **Docs home** — where to find what, and the end-of-session routine |
| [`docs/implementation-plan.md`](docs/implementation-plan.md) | **What we build, how, and when** — result of the design session |
| [`docs/project-brief.md`](docs/project-brief.md) | The assignment distilled: phases P1–P7, criteria C1–C7, deadlines, lecture guidelines we follow |
| [`docs/requirements/`](docs/requirements/) | Requirements of the environment (ENV-xx, NFR-xx) and traceability to the grading criteria |
| [`docs/roadmap.md`](docs/roadmap.md) · [`docs/demo-plan.md`](docs/demo-plan.md) | Weekly plan until the deadlines · 12-minute demo script |
| [`docs/decisions/`](docs/decisions/) | Architecture Decision Records (ADRs) — every non-trivial design decision, with alternatives and reasons |
| [`docs/discussions/`](docs/discussions/) | Dated logs of our design discussions (with each other and with AI tools) and their outcomes |
| [`docs/architecture/`](docs/architecture/) | Architecture of the environment itself: agents, artefact flow, UML of our own system |
| [`docs/code-structure.md`](docs/code-structure.md) | How the code is organised, module by module — kept in sync with `src/` |
| [`docs/report-notes/`](docs/report-notes/) | Raw material for the individual reports: AI-tool usage log, failure log |
| `scripts/check_docs.py` | Docs consistency check (broken links, ADR index) — runs in CI on every push |
| `src/` | The environment (created once the stack is decided) |
| `showcases/` | The three showcase projects (small / medium / large) with all generated artefacts |

## Team

- Torsten Schmälzle
- Valeria

## Deadlines (from the Project Requirements PDF — "to be confirmed")

| Deliverable | Date |
|---|---|
| Presentation + live demo (~12 min) | 7 or 14 Dec 2026 |
| Code submission (GitHub link) | 16 Dec 2026, 23:59 CET |
| Individual report (6 pages) | 30 Dec 2026, 23:59 CET |
