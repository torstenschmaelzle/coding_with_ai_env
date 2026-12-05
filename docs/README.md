# Documentation

Everything about how we design and build the environment — and the raw material for the presentation
and the individual reports.

## Start here

| If you want to… | Read |
|---|---|
| Understand the assignment | [`project-brief.md`](project-brief.md) |
| Know what the environment must do | [`requirements/environment-requirements.md`](requirements/environment-requirements.md) |
| See which requirement covers which grading criterion | [`requirements/traceability.md`](requirements/traceability.md) |
| See per criterion what is implemented and tested, and the gaps (generated) | [`criteria-evidence.md`](criteria-evidence.md) |
| Know why something is the way it is | [`decisions/`](decisions/) (ADRs) |
| **Know what we build, how, and when** | [`implementation-plan.md`](implementation-plan.md) |
| Know what is still undecided | [`open-questions.md`](open-questions.md) |
| Catch up on a design session | [`discussions/`](discussions/) |
| Understand the architecture | [`architecture/overview.md`](architecture/overview.md) |
| Know which documents the environment generates per showcase | [`artefact-catalogue.md`](artefact-catalogue.md) |
| Find where code lives | [`code-structure.md`](code-structure.md) |
| See the plan until the deadlines | [`roadmap.md`](roadmap.md) |
| Prepare the presentation | [`demo-plan.md`](demo-plan.md) |
| Look up a term | [`glossary.md`](glossary.md) |
| **See who changed what, where, why, with which AI tool** | [`changelog.md`](changelog.md) (generated) · rules in [`CONTRIBUTING.md`](../CONTRIBUTING.md) |
| Write the report | [`report-notes/`](report-notes/) |

## How the documentation flows through the design process

```mermaid
flowchart LR
    S[Design session] -->|log| D[discussions/YYYY-MM-DD-*.md]
    D -->|undecided| Q[open-questions.md]
    D -->|decided| A[decisions/NNNN-*.md]
    Q -->|resolved| A
    A -->|shapes| R[requirements/ + architecture/]
    R -->|built as| C[src/ + code-structure.md]
    C -->|evidence| T[requirements/traceability.md]
    S & C -->|AI usage, failures| N[report-notes/]
    C -->|git log + trailers| L[changelog.md]
    L -->|who/what/why/AI tool| P
    T & A & N -->|feeds| P[presentation + reports]
```

## Session routine (≈ 5 minutes at the end of every working session)

0. Work on a branch, commit with `Refs:` and `AI-Tool:` trailers, open a PR ([CONTRIBUTING](../CONTRIBUTING.md)).
1. Write or extend today's entry in `discussions/`.
2. Every decision made → ADR (copy `decisions/0000-template.md`), add it to the ADR index.
3. Every new question → `open-questions.md`; resolved ones move to *Resolved* with the ADR link.
4. Code changed → `code-structure.md` updated, `traceability.md` evidence column updated.
5. AI tools used / agents failed / UML helped (or not) to understand code → one line each in `report-notes/`.
6. `python scripts/trace_report.py` and `python scripts/check_docs.py` pass.
7. Weekly: `python scripts/changelog.py` on a `docs/changelog-wNN` branch → PR.
