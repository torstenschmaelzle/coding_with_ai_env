# 0002 — Docs as code: Markdown + Mermaid in the repo

- **Status:** Proposed
- **Date:** 2026-11-09
- **Deciders:** Torsten (to confirm with partner)
- **Discussion:** [2026-11-09 kick-off](../discussions/2026-11-09-kickoff.md)
- **Affects criteria:** C4

## Context

We need a place for project documentation (decisions, architecture, code structure) that both of us
and our AI coding tools can read and edit, and that graders see when they open the repo.

## Options considered

1. **Notion / Google Docs** — nice editing, but outside the repo; graders and coding agents don't see it.
2. **MkDocs / Docusaurus site** — pretty, but a build step to maintain for little gain.
3. **Plain Markdown + Mermaid in `docs/`** — GitHub renders both natively; agents read it directly; diffs in PRs.

## Decision

Option 3. Diagrams *about our own environment* are Mermaid inside Markdown. (Which notation the
environment uses for the *generated* UML is a separate decision — see open questions.)

## Consequences

- No tooling to maintain; everything is versioned with the code.
- If we later want a site, MkDocs can render the same folder without restructuring.
