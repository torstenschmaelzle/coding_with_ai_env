# Contributing — how we change this repo

Every change must answer four questions **in the repo itself**, so graders (and our own reports) can
reconstruct the project without our chat histories:

| Question | Where the answer lives |
|---|---|
| **What** changed, **where**? | Commit header `type(scope): summary` + the PR diff |
| **Who** changed it? | Git author + `Co-Authored-By:` trailers + PR author and reviewer |
| **Why**? | Commit body + PR "Why" section + linked ADR / issue / requirement |
| **With which AI tool**? | `AI-Tool:` trailer, or a `Co-Authored-By:` trailer naming the AI model + PR "AI assistance" section |

The rules are decided in [ADR 0012](docs/decisions/0012-documentation-and-attribution-workflow.md).
They are checked in CI ([`scripts/check_commits.py`](scripts/check_commits.py)) and summarised
automatically in [`docs/changelog.md`](docs/changelog.md).

## 1. One-time setup (each of us)

```bash
git config commit.template .gitmessage   # pre-filled commit message with the trailers
git config core.hooksPath .githooks      # rejects malformed messages and pushes to main
git config user.name "First Last"        # same spelling every time; add aliases to .mailmap
python -m pip install -r requirements-dev.txt
```

Copy `.env.example` to `.env` and put in the **OpenRouter key the lab gave our group** (ADR 0004).
`.env` is git-ignored — never commit it, never paste it into an issue, PR, log or prompt.

## 2. Branches — never commit to `main`

`main` only changes through merged pull requests. Before the **first** commit of any work:

```bash
git switch main && git pull
git switch -c <type>/<short-topic>       # e.g. feat/llm-client, docs/adr-0013, fix/drift-rename
```

- One branch = one topic = one PR. Keep PRs small (≤ ~400 changed lines where possible).
- The other person reviews and merges with **Create a merge commit** (the only merge method enabled:
  squash would erase per-commit authorship and AI-tool trailers, rebase would hide where the PR began).
- Delete the branch after merging.
- AI coding tools follow the same rule (see [`AGENTS.md`](AGENTS.md)).

## 3. Commit messages

```text
feat(llm): add replay cache to LLMClient          <- type(scope): summary, ≤ 72 chars, imperative

The demo must not depend on live calls; replay-strict  <- WHY (required). What alternatives, what risk.
makes every cache miss visible instead of silent.

Refs: ENV-05, NFR-04, ADR-0009                    <- what it implements / decides / closes
AI-Tool: Claude Code (agentic)                    <- tool (mode), or "none"
Co-Authored-By: Valeria <…>                       <- optional: pair work, AI co-author lines
```

| Field | Allowed values |
|---|---|
| `type` | `feat` `fix` `docs` `test` `refactor` `perf` `build` `ci` `chore` `design` (ADRs, UML of our own system) `revert` |
| `scope` | the area touched, matching [`code-structure.md`](docs/code-structure.md): `orchestrator` `agents` `llm` `artefacts` `render` `consistency` `adapters` `testing` `deploy` `mcp` `ui` `cli` · `showcase/small` `showcase/medium` `showcase/large` · `docs` `process` `adr` `report` |
| `Refs:` | `ENV-xx`, `NFR-xx` ([requirements](docs/requirements/environment-requirements.md)), `ADR-NNNN`, `Qn` ([open questions](docs/open-questions.md)), `C1`–`C7`, `P1`–`P7`, `#issue` — comma-separated, or `none` |
| `AI-Tool:` | `Tool (mode)`, mode = `prompting` \| `completion` \| `agentic` (the three modes the report asks about); several comma-separated; or `none` |

**What CI enforces (relaxed on 13 Dec 2026, [ADR 0038](docs/decisions/0038-relaxed-commit-lint.md)).** The check fails only on what the tools rely on: the header form
`type(scope): summary` with a known type and a scope (several scopes comma-separated, e.g. `fix(p5,p7):`), a
malformed `Refs:` or `AI-Tool:` value, and a commit with no record of the AI tool at all. A `Co-Authored-By:`
trailer that names an AI model counts as that record, since almost all our commits are made with AI tools.
A missing why line, a missing `Refs:` trailer and a header over 72 characters are printed as warnings and do
not fail. We relaxed this at submission time because 30 commits of the final branch broke these style rules,
and fixing them would have meant rewriting shared history. The template above is still what we aim for.

One logical change per commit. If the summary needs "and", it is probably two commits.

## 4. Pull requests

- Title in the same `type(scope): summary` form.
- Fill in the [PR template](.github/pull_request_template.md): what, why, requirement/issue links,
  how it was tested, AI assistance, docs updated.
- Link the issue with `Closes #N`. Put the PR in the current week's milestone (`W1`–`W4`) and add
  labels: phase (`P1`–`P7`), criterion (`C1`–`C7`), owner (`owner:torsten` / `owner:valeria`), and
  `ai-assisted` if any AI tool wrote part of it.
- CI must be green: docs check, commit lint, tests, traceability table.

## 5. Traceability in our own code

We apply to ourselves what the environment does for generated projects:

```python
# implements: ENV-10, ENV-11          <- at the top of a module (or above a class) in src/
@pytest.mark.req("ENV-11")            <- on every test of the environment in tests/
```

`python scripts/trace_report.py` regenerates the requirement → implementation → test table in
[`traceability.md`](docs/requirements/traceability.md); CI fails if it is stale.

## 6. What else to update in the same PR

| You… | …also update |
|---|---|
| add / move / remove a module | [`docs/code-structure.md`](docs/code-structure.md) (CI checks every `src/env/*` package has a section) |
| make a design decision | new ADR from [`0000-template.md`](docs/decisions/0000-template.md) + ADR index; never edit an accepted ADR — supersede it |
| change what the environment must do | [`environment-requirements.md`](docs/requirements/environment-requirements.md) + its change log |
| used an AI tool for a non-trivial task | one row in [`ai-tool-log.md`](docs/report-notes/ai-tool-log.md) with the PR link |
| saw an agent of the environment fail | one row in [`failure-log.md`](docs/report-notes/failure-log.md) |
| learnt something about the generated code from the UML (or didn't) | one row in [`understanding-log.md`](docs/report-notes/understanding-log.md) |
| finished a working session | the session routine in [`docs/README.md`](docs/README.md) |

Weekly (Sunday, whoever merges last): `python scripts/changelog.py`, commit on a `docs/changelog-wNN`
branch, PR.
