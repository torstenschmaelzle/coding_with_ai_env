# 2026-11-19 — Merging the P1–P6 stack and reviewing the code

**Participants:** Valeria (AI tools used: Claude Code, cloud, agentic — merged the PRs, reviewed `src/env/`,
fixed the findings on `fix/review-findings`)

## Context

PRs #2–#6 and #8–#11 were stacked, each on the previous one; #7 (ADR 0013) had the whole stack merged in.
Valeria merged them into `main` bottom-up as merge commits (#2 → #3 → #4 → #5 → #6 → #8 → #9 → #10 → #11),
then #7, which by then only added the ADR and its documentation. CI on `main` is green.
The middle PRs had a failing docs check only because of a stale traceability table, fixed at the top of
the stack.

The review then read the whole environment: artefacts, LLM client, orchestrator, agents, Python adapter,
drift, test runner, deployment, UI.

## Review findings

Most important first. All are fixed on `fix/review-findings`, one commit each, with a regression test
that fails without the fix.

1. **P6 probed the environment itself.** The UI runs on 8000 and the deployment prompt suggests 8000, so
   started from the UI the smoke test reached the UI instead of the app: a `/health` check failed with a
   misleading timeout, a `/` check could pass although the app never started. → uvicorn apps and Docker
   are checked on a free port; other commands fail at once with "port in use"; an answer after the app
   process exited never counts.
2. **Drift missed traces to deleted design elements.** Any symbol with a `# trace:` comment was skipped,
   so after removing a class from the design the drift report stayed empty — the C2 maintenance case.
   → new kind `stale_trace`.
3. **False drift for names with spaces or hyphens.** `Check-In Desk` / `check in` are `CheckInDesk` /
   `check_in` in the code, but the comparison only dropped underscores. → names compare on letters and
   digits only.
4. **An invalid LLM answer stayed in the cache.** In replay mode the failed answer and its failed repairs
   replayed forever, so "retry" at the error gate could not succeed. → a chain that ends invalid is
   removed from the cache.
5. **The LLM-chosen start command ran as given** (local P6, and unquoted in `run.sh`). → only
   `python -m app…`, `python app/….py`, `uvicorn app…:…` with plain arguments; NFR-02 v0.3 no longer
   calls the test process a sandbox.
6. Deployment files and smoke test used different ports when the entry point named none. → one
   `resolve_port`.
7. Reject left generated code/tests/deploy files behind. → reset of everything since the last approval.
8. An `update` op could set `status: approved`. → only a gate approves.
9. "IDs are never reused" did not hold for discarded drafts. → documented as intended ("never once
   committed"), pinned by a test, Q21.
10. The LLM error gate was an `interrupt` inside the work node, so after one retry the next failure was
    retried once more without asking. → pure `llm_error` node.
11. Smaller: compose env values were Python repr, Dockerfile `CMD` unescaped, colliding module names
    overwrote each other (or `app/main.py`), a double click could approve the *next* gate unseen.
12. A render test failed in the cloud sandbox because PlantUML writes `≤` as UTF-8 there and as an entity
    in CI. → the test accepts both.

## Outcomes

- `main` holds P1–P6 and ADR 0013 (still *Proposed*, Q19).
- Branch `fix/review-findings` (local, for Valeria's review before pushing): one commit per finding plus
  docs. 154 tests green, docs and traceability checks green.
- NFR-02 v0.3 ([requirements](../requirements/environment-requirements.md)).

## Open questions

- Q21 — keep reusing IDs of discarded drafts? (proposal: yes, "never reused once committed")
- Not changed: in `live` mode a retried P2 regenerates and pays for every view again (replay mode serves
  them from the cache). Fine for now; revisit if live runs get expensive.
