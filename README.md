# AI-Assisted Software Engineering Environment

Group project for **Coding with AI** (HSG, WS 2026, Prof. Dr. Guido Salvaneschi / Dr. Luca Di Grazia).

A multi-agent, LLM-based environment that accompanies a developer through a whole software project:
requirements → UML design → design refinement → code → tests → deployment → maintenance,
with the developer approving every step and all artefacts kept consistent under change.

> Status: **W4** — P1–P7 run end to end: requirements, design (all views, reviewed one at a time), a P3 design
> critique whose ticked findings become design change sets (ADR 0020), code, tests per requirement, deployment that
> must really run, and maintenance tickets with change sets (ADR 0014–0017). Every agent is one call with its whole
> context; the system runs every check (ADR 0035, 0036). Stack: Python, LangGraph, DeepSeek
> V4.1 Flash via OpenRouter, FastAPI + HTMX, PlantUML. See [`docs/implementation-plan.md`](docs/implementation-plan.md).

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
python -m venv .venv && source .venv/bin/activate
python -m pip install -e ".[dev]"
python scripts/fetch_plantuml.py   # pinned PlantUML jar into .tools/ (no Graphviz needed)
env ping               # one live call: is the key working? (any of OPENROUTER_/ANTHROPIC_/OPENAI_API_KEY, ADR 0024)
env serve              # web UI on http://127.0.0.1:8000 — P1 requirements → P6 deployment
                       # (--seeded-faults 0 turns off the P5 test-strength check, ADR 0022)
python -m pytest       # tests of the environment
```

### Try it

**In the browser:** `env serve`, open http://127.0.0.1:8000, paste a description (e.g. from
`showcases/*/00-input/description.md`) and walk through the gates: clarifying questions → requirements →
design (clickable diagrams) → code → tests per requirement → deployment. Every gate lets you approve,
give feedback and regenerate, or reject. A small project takes about 5 minutes and ~150k tokens live.

**Headless** (same graph, gates answered from a script, default: approve everything):

```bash
env run showcases/small-tictactoe/00-input/description.md
env run showcases/medium-room-booking/00-input/description.md --script showcases/medium-room-booking/00-input/answers.json
```

Projects are created under `.env-home/projects/<run-id>/` (git-ignored, one git commit per approved gate):
`model/model.json` (requirements, design, tests, traces), `03-code/`, `04-tests/`, `05-deploy/`.

| Setting (env var or `.env`) | Values | Default |
|---|---|---|
| `LLM_MODE` | `replay` (cache first, live on a miss) · `record` · `live` · `replay-strict` (demo: a miss is an error) | `replay` |
| `LLM_REASONING` | DeepSeek's hidden reasoning: `off` · `low` · `medium` · `high` · `default` | `low` |
| `DEPLOY_MODE` | P6 run check: `auto` (Docker if a daemon runs) · `docker` · `local` | `auto` |
| `ENV_LEAN` | `1`: the whole design in one call, findings inform, one fault-judged fix attempt (ADR 0033) · `0`: view by view | `1` |
| `ENV_RUN_BUDGET_USD` | hard dollar cap per run; once spent, the run stops at the error gate | off |
| `ENV_OR_MAX_OUT` | OpenRouter: highest price per M output tokens a DeepSeek host may charge (`0`: no cap) | `0.30` |
| `ENV_LLM_MAX_OUT` | most tokens one DeepSeek answer may have | `32000` |
| `ENV_LLM_DEADLINE` | seconds one attempt of a call may take before it counts as hung | `1800` |

### env-tools over MCP

Eleven read-only tools look things up in a project (ADR 0018). Since ADR 0035 the environment's own agents do not
call tools: each gets its whole context in one call. The tools stay available to outside clients through an MCP
server (ADR 0019), e.g. Claude Code:

```bash
claude mcp add env-tools -- "$PWD/.venv/bin/python" -m env.mcp --project "$PWD/.env-home/projects/<run-id>"
```

Then ask it things like "what does REQ-002 affect?" (`query_trace`), "what would changing CLS-003 touch?"
(`what_if`) or "which tests cover REQ-001 and did they pass?" (`test_results`). The server only reads.

## Known limits

What our own runs and reviews showed (details in [`failure-log.md`](docs/report-notes/failure-log.md)). We say
*check* and *test*, never *verify*: nothing here is a proof (see [glossary](docs/glossary.md)).

- **Green tests are not a working program.** In the Number Guess run the generated tests passed while the game looped
  forever on end of input; only running the app showed it. P6 now feeds a CLI its input and requires it to end, but
  behaviour no test asks about can still be wrong — try the app.
- **Tests come from the acceptance criteria.** What the criteria do not say is not tested; P5 shows results per
  requirement, not coverage of the code.
- **Drift is structural.** Code is compared with the class design by names, signatures and `# trace:` comments, not
  by what a method does.
- **Impact follows trace links.** Code or tests without a trace to the changed element are not reached (seen once in
  the Number Guess run, fixed for the entry point and tests; untraced hand-written code stays invisible).
- **Change assessment is an LLM judgement.** Whether a change is *fundamental*, and which requirements it modifies,
  is proposed by the RequirementsAgent; the impact computed from it is deterministic, and the developer reviews both.
- **The P3 critique is a judgement, not a check.** It finds real problems (in our runs: a rule attached to the wrong
  message, a missing repository), but it can miss things or suggest changes that are not needed — the developer
  ticks what to apply. After P3 is approved, later design changes get the consistency pass, not a new critique.
- **One model by default.** The lab key allows only DeepSeek V4.1 Flash. With an Anthropic or OpenAI key the header switches to Claude or GPT (ADR 0024), but the showcases and the demo cache are recorded with DeepSeek.
- **Generated code runs as you.** Tests and the app run in a subprocess with a timeout and no secrets, not in an
  isolated sandbox (NFR-02); Docker is used for P6 only when a daemon runs. Generated projects are Python only.

## Deadlines (from the Project Requirements PDF — "to be confirmed")

| Deliverable | Date |
|---|---|
| Presentation + live demo (~12 min) | 7 or 14 Dec 2026 |
| Code submission (GitHub link) | 16 Dec 2026, 23:59 CET |
| Individual report (6 pages) | 30 Dec 2026, 23:59 CET |
