# 0001 — Record design decisions as ADRs, discussions as dated logs

- **Status:** Accepted
- **Date:** 2026-11-09
- **Deciders:** Torsten
- **Discussion:** [2026-11-09 kick-off](../discussions/2026-11-09-kickoff.md)
- **Affects criteria:** C4, individual report

## Context

The report must describe the design choices "and the ones you changed along the way", and reflect on
how AI tools were used to build the environment. Much of the design will be discussed in chat (with each
other and with AI assistants), where it gets lost.

## Options considered

1. **Chat history / memory only** — zero effort, but not reviewable, not in the repo, not citable.
2. **One big design doc** — easy to read, but changes overwrite history; the "change of direction" disappears.
3. **ADRs + dated discussion logs in the repo** — decisions are immutable and numbered; discussions keep the reasoning and open questions.

## Decision

Option 3. `docs/decisions/` holds ADRs (immutable once accepted, superseded rather than edited);
`docs/discussions/` holds one dated log per working session; `docs/open-questions.md` is the living
list of what is still undecided.

## Consequences

- Every session ends with: update the discussion log, move resolved questions into ADRs.
- The ADR index becomes the backbone of the report's "design choices" section.
- Small overhead per decision (~5 min).
