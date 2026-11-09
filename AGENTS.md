# Instructions for AI coding assistants

This repo is the group project for HSG "Coding with AI" (WS 2026): a multi-agent environment that supports
the whole software engineering process. Read [`docs/project-brief.md`](docs/project-brief.md) first.

## Before you change anything

1. Check [`docs/decisions/`](docs/decisions/) — don't contradict an accepted ADR. If a change needs a new design decision, propose an ADR (status `Proposed`) instead of silently deciding.
2. Check [`docs/code-structure.md`](docs/code-structure.md) for where code belongs.

## When you change code

- Update `docs/code-structure.md` in the same change if you add, move or remove a module.
- Keep agents least-privilege: an agent only gets the tools it needs.
- All LLM calls go through the provider abstraction (once it exists).
- Add or update tests for the environment itself.

## When a session produces design discussion

- Add/extend the dated entry in `docs/discussions/`.
- Add unresolved points to `docs/open-questions.md`.
- Add a row to `docs/report-notes/ai-tool-log.md` (tool, mode, task, did it work).
- Log agent failures in `docs/report-notes/failure-log.md`.

## Style

- Markdown docs, Mermaid for diagrams about this repo.
- Short and precise; no filler.
