# Instructions for AI coding assistants

This repo is the group project for HSG "Coding with AI" (WS 2026): a multi-agent environment that supports
the whole software engineering process. Read [`docs/project-brief.md`](docs/project-brief.md) first.

## Git rules (mandatory — see [`CONTRIBUTING.md`](CONTRIBUTING.md))

- **Never commit to `main`.** Before the first commit: `git switch -c <type>/<topic>`. Changes reach `main` only through a PR.
- Commit messages: `type(scope): summary` (≤ 72 chars), a body saying **why**, then the trailers
  `Refs: ENV-xx, ADR-NNNN, #issue` (or `none`) and `AI-Tool: <your tool name> (agentic)`.
  Add a `Co-Authored-By:` line for yourself. `scripts/check_commits.py` must pass.
- Never read, print, commit or log `.env` or the OpenRouter key.

## Before you change anything

1. Check [`docs/decisions/`](docs/decisions/) — don't contradict an accepted ADR. If a change needs a new design decision, propose an ADR (status `Proposed`) instead of silently deciding.
2. Check [`docs/code-structure.md`](docs/code-structure.md) for where code belongs.

## When you change code

- Update `docs/code-structure.md` in the same change if you add, move or remove a module.
- Keep agents least-privilege: an agent only gets the tools it needs.
- All LLM calls go through the provider abstraction (once it exists).
- Add or update tests for the environment itself; mark each with `@pytest.mark.req("ENV-xx")`.
- Put `# implements: ENV-xx` at the top of modules that implement a requirement, then run `python scripts/trace_report.py`.

## When a session produces design discussion

- Add/extend the dated entry in `docs/discussions/`.
- Add unresolved points to `docs/open-questions.md`.
- Add a row to `docs/report-notes/ai-tool-log.md` (tool, mode, task, did it work).
- Log agent failures in `docs/report-notes/failure-log.md`.
- Before finishing: `python scripts/check_docs.py` and `python -m pytest scripts/tests -q` must pass.

## Style

- Markdown docs, Mermaid for diagrams about this repo.
- Short and precise; no filler.
