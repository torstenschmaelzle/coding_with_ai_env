# 0012 — Documentation and attribution workflow: branches, PRs, commit trailers, generated changelog

- **Status:** Accepted (2026-11-12)
- **Date:** 2026-11-12
- **Deciders:** Torsten, Valeria
- **Note:** Amended by [ADR 0038](0038-relaxed-commit-lint.md): a missing why line, `Refs:` trailer or a long header is a warning; a `Co-Authored-By:` AI trailer records the AI tool.
- **Discussion:** [2026-11-12 documentation workflow](../discussions/2026-11-12-documentation-workflow.md)
- **Affects criteria:** C4 (documentation), C5, individual report ("which AI tools, which mode, which tasks")

## Context

We want every change to answer *what, where, who, why, with which AI tool* — for the graders, for the
two individual reports (which must describe design changes and AI-tool use), and because our
environment's whole pitch is traceability. A review on 2026-11-12 found the conventions of ADR 0001
were not enforced: 16 commits pushed straight to `main`, one author, free-text messages without
reasons, no PRs or issues, and the partner not yet a collaborator. Branch protection is unavailable on
a private repo without GitHub Pro.

## Options considered

1. **Conventions only (status quo)** — zero cost; already failed within one day.
2. **Wiki / Notion change log** — readable, but duplicated by hand and drifts from git.
3. **Make git the database** — branch + PR per topic, structured commit messages with machine-readable
   trailers (`Refs:`, `AI-Tool:`), checked in CI and by a local hook; changelog and traceability table
   *generated* from history and code markers.

## Decision

Option 3, specified in [CONTRIBUTING.md](../../CONTRIBUTING.md):
- `main` changes only through PRs, merged with a merge commit by the other team member; local
  `pre-push` hook + CI `branch-guard` job until branch protection is available (GitHub Pro via the
  Student Developer Pack, or a public repo).
- Commits: `type(scope): summary`, a *why* body, `Refs:` and `AI-Tool: Tool (mode)` trailers —
  linted by `scripts/check_commits.py` (CI on every PR, local `commit-msg` hook).
- `docs/changelog.md` generated weekly by `scripts/changelog.py` (who / what / why / refs / AI tool,
  with per-author and per-tool statistics).
- Our own code carries `# implements: ENV-xx`, our tests `@pytest.mark.req("ENV-xx")`;
  `scripts/trace_report.py` generates the requirement → code → test table, CI fails if stale.
- GitHub milestones W1–W4 and labels for phase, criterion, owner and `ai-assisted`.

## Consequences

- ~1 minute extra per commit; the report's AI-tool section gets real numbers instead of memories.
- Commits before 2026-11-12 stay as they are and appear as "legacy" in the changelog.
- The same mechanism (IDs in code and tests, generated trace table) is a live example of what the
  environment does for generated projects — usable in the presentation.
- If the lint gets in the way of real work (e.g. many rejected commits), relax it via a superseding ADR
  rather than bypassing it.
