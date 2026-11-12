# AI-Assisted Software Engineering Environment

Group project for **Coding with AI** (HSG, WS 2026, Prof. Dr. Guido Salvaneschi / Dr. Luca Di Grazia).

A multi-agent, LLM-based environment that accompanies a developer through a whole software project:
requirements → UML design → design refinement → code → tests → deployment → maintenance,
with the developer approving every step and all artefacts kept consistent under change.

> Status: **W1 in progress** — P1 (clarifying questions → requirements → approval) runs end to end. Stack: Python, LangGraph, DeepSeek V4.1 Flash via
> OpenRouter, FastAPI + HTMX, PlantUML. See [`docs/implementation-plan.md`](docs/implementation-plan.md).

## Repository map

| Path | What lives there |
|---|---|
| [`docs/README.md`](docs/README.md) | **Docs home** — where to find what, and the end-of-session routine |
| [`CONTRIBUTING.md`](CONTRIBUTING.md) | **How we change the repo** — branches, PRs, commit convention (who / what / why / AI tool) |
| [`docs/changelog.md`](docs/changelog.md) | Generated history of every change with author, reason, references and AI tool |
| [`docs/implementation-plan.md`](docs/implementation-plan.md) | **What we build, how, and when** — result of the design session |
| [`docs/project-brief.md`](docs/project-brief.md) | The assignment distilled: phases P1–P7, criteria C1–C7, deadlines, lecture guidelines we follow |
| [`docs/requirements/`](docs/requirements/) | Requirements of the environment (ENV-xx, NFR-xx) and traceability to the grading criteria |
| [`docs/roadmap.md`](docs/roadmap.md) · [`docs/demo-plan.md`](docs/demo-plan.md) | Weekly plan until the deadlines · 12-minute demo script |
| [`docs/decisions/`](docs/decisions/) | Architecture Decision Records (ADRs) — every non-trivial design decision, with alternatives and reasons |
| [`docs/discussions/`](docs/discussions/) | Dated logs of our design discussions (with each other and with AI tools) and their outcomes |
| [`docs/architecture/`](docs/architecture/) | Architecture of the environment itself: agents, artefact flow, UML of our own system |
| [`docs/code-structure.md`](docs/code-structure.md) | How the code is organised, module by module — kept in sync with `src/` |
| [`docs/report-notes/`](docs/report-notes/) | Raw material for the individual reports: AI-tool usage log, failure log |
| `scripts/` | `check_docs.py` (links, indexes, requirement IDs, code-structure coverage) · `check_commits.py` (commit convention) · `changelog.py` · `trace_report.py` — all run in CI · `setup_github.sh` (labels, milestones, merge settings) |
| `src/` | The environment (W1 onwards; layout in [`docs/code-structure.md`](docs/code-structure.md)) |
| `showcases/` | The three showcase projects (small / medium / large) with all generated artefacts |

## Team

- Torsten Schmälzle
- Valeria

## Getting started

```bash
git config commit.template .gitmessage && git config core.hooksPath .githooks
python -m pip install -r requirements-dev.txt
cp .env.example .env   # add the OpenRouter key the lab gave our group — never commit .env
```

Run the environment (needs Python ≥ 3.12 and Java ≥ 11 for diagrams):

```bash
python -m pip install -e ".[dev]"
python scripts/fetch_plantuml.py   # pinned PlantUML jar into .tools/ (no Graphviz needed)
env ping               # one live call: is the lab key working?
env serve              # web UI on http://127.0.0.1:8000 — P1 requirements works end to end (W1)
python -m pytest       # tests of the environment
```

## Deadlines (from the Project Requirements PDF — "to be confirmed")

| Deliverable | Date |
|---|---|
| Presentation + live demo (~12 min) | 7 or 14 Dec 2026 |
| Code submission (GitHub link) | 16 Dec 2026, 23:59 CET |
| Individual report (6 pages) | 30 Dec 2026, 23:59 CET |
