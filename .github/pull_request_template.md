<!-- Title: type(scope): summary — same convention as commits (CONTRIBUTING.md §3) -->

## What
<!-- What changed, and where (modules / docs). -->

## Why
<!-- The problem this solves; alternatives considered. Link the decision if there is one. -->

## Links
- Requirements: <!-- ENV-xx / NFR-xx -->
- Decision: <!-- ADR-NNNN, or "none" -->
- Closes: <!-- #issue -->
- Grading criteria served: <!-- C1–C7 -->

## How it was tested
<!-- Commands run and results, showcase used, screenshots for UI changes. "Not tested" must be explicit. -->

## AI assistance
| Tool | Mode (prompting / completion / agentic) | What it did | What we changed / rejected |
|---|---|---|---|
| | | | |

## Checklist
- [ ] Branch is not `main`; commits follow the convention (CI: commit lint)
- [ ] Tests for the environment added/updated, marked with `@pytest.mark.req("ENV-xx")`
- [ ] `docs/code-structure.md` updated (module added / moved / removed)
- [ ] New design decision → ADR + index; requirement changed → requirements change log
- [ ] `python scripts/trace_report.py` run (traceability table up to date)
- [ ] Row added to `ai-tool-log.md` / `failure-log.md` / `understanding-log.md` where relevant
- [ ] Milestone (W1–W4) and labels (phase, criterion, owner, `ai-assisted`) set
- [ ] Reviewed by the other team member
