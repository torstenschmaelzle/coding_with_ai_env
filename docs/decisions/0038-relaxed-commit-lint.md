# 0038 — Relaxed commit lint: format and AI-tool record are errors, style rules are warnings

- **Status:** Proposed
- **Date:** 2026-12-13
- **Deciders:** Valeria, Torsten (to confirm)
- **Affects criteria:** C4 (documentation), individual report ("which AI tools, which mode, which tasks")
- **Amends:** ADR 0012 (commit trailers checked in CI)
- **Discussion:** PR #29 (final state into `main`), CI run of 2026-12-13

## Context

ADR 0012 made every commit carry a why line, a `Refs:` trailer and an `AI-Tool:` trailer, and capped the header
at 72 characters; `scripts/check_commits.py` fails CI on any of them. The PR that brings the final branch into
`main` failed this check on 30 of its 174 commits: 25 without `Refs:`, 16 without `AI-Tool:`, 20 with a longer
header, 3 without a why line, and one header with two scopes (`fix(p5,p7):`). All 30 carry a
`Co-Authored-By: Claude …` trailer, so the AI tool is recorded, only not in the `AI-Tool:` form. ADR 0012 says to
relax the lint through a new ADR rather than bypass it.

## Options considered

1. **Rewrite the 30 commit messages** (rebase + force-push): 90 commits get new hashes, 33 hashes cited in
   `docs/report-notes/` break, the shared branch diverges, and `AI-Tool:` values would be added after the fact.
2. **A baseline file that exempts the 30 commits**: keeps the strict rule, but the rule is stricter than what we
   need, and the next long header fails again.
3. **Relax the rule**: keep as errors what the tools rely on, make the style rules warnings.

## Decision

Option 3, in `scripts/check_commits.py` and `CONTRIBUTING.md` §3.

- **Errors** (fail CI and the commit-msg hook): header `type(scope): summary` with a known type and a scope,
  several scopes comma-separated; a malformed `Refs:` or `AI-Tool:` value; no record of the AI tool. A
  `Co-Authored-By:` trailer that names an AI model counts as that record.
- **Warnings** (printed, do not fail): a missing why line, a missing `Refs:` trailer, a header over 72 characters.

## Consequences

- `main` shows a green commit check, and every finding is still listed in the CI log.
- The changelog keeps working: it needs the header form, which stays an error.
- Fewer commits will name a requirement or decision. The PR template's "Links" section still asks for them.
