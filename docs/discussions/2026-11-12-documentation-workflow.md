# 2026-11-12 — Plan review and documentation workflow

**Participants:** Torsten (AI tools used: Claude Code desktop, agentic)

## Context

Torsten asked for a check of the repo against the Project Requirements PDF: does the plan cover all
requirements, is it ready to implement, will it stand out — and above all, is the setup ready to
document *which changes were made where, by whom and why* over the whole implementation.

## Discussion

**Plan vs. requirements.** The implementation plan covers P1–P7 and C1–C7 with concrete evidence per
criterion. Gaps found:
- NFR-03 ("no single API key", Must) contradicted ADR 0004 (instructors allow one key).
- `environment-requirements.md` was still v0.1 and NFR-02 named a container sandbox that the plan
  replaced with a stripped subprocess.
- Plan tasks did not cite ENV IDs.
- The medium showcase's HTML front end sits outside the UML (hidden drift area).
- Nowhere to collect C5 evidence ("did the UML help us understand the code?").
- The TypeScript large showcase remains the biggest C6 risk (kept on purpose, see design session).

**Readiness.** Technically ready; formally not — ADRs 0002, 0007–0011 are Proposed, the work split (Q1b)
and plan acceptance (Q14) are open, and Valeria is not yet a collaborator on GitHub. W1 is at risk:
schema v0 is due 13 Nov and no code exists yet.

**Documentation.** The structure (ADRs, discussion logs, report notes, templates) is good, but nothing
enforced it: all 16 commits were pushed to `main` by one author, with free-text messages, no reasons,
no PRs or issues. Several docs contradicted the plan (architecture overview with 7 agents incl. a
"consistency agent", stale code-structure layout, showcase placeholders).

**API key (Torsten).** Use the OpenRouter key the lab gave us, once the environment can run for the
first time. No second provider.

## Outcomes

- [ADR 0012](../decisions/0012-documentation-and-attribution-workflow.md) (Proposed): branch + PR per topic,
  commit convention with `Refs:` / `AI-Tool:` trailers, CI lint, generated changelog and traceability table.
- New: [`CONTRIBUTING.md`](../../CONTRIBUTING.md), `.gitmessage`, `.githooks/` (commit-msg lint, no push to main),
  `scripts/check_commits.py`, `scripts/changelog.py`, `scripts/trace_report.py`, extended `scripts/check_docs.py`
  (discussion index, requirement IDs defined, code-structure coverage) with 28 tests; CI runs all of them.
- [`docs/changelog.md`](../changelog.md) generated; [`understanding-log.md`](../report-notes/understanding-log.md) added.
- Requirements v0.2: NFR-02 and NFR-03 rewritten; plan-task ↔ requirement map in
  [`traceability.md`](../requirements/traceability.md).
- Stale docs aligned with the plan: architecture overview, code structure, showcases README.
- GitHub: milestones W1–W4 + deadlines, labels for phase / criterion / owner / `ai-assisted`;
  merge method restricted to merge commits, branches auto-deleted after merge.
- Q13 resolved (lab key only).

## Open questions

- Q16: Valeria's GitHub username → add as collaborator (needed before she can push or review).
- Q17: Get GitHub Pro via the Student Developer Pack to turn on real branch protection?
- Q14 now also covers ADR 0012.

## Addendum (later the same day)

- Valeria agreed to the implementation plan and ADRs 0002, 0007–0012 → all **Accepted** (Q14, Q1b resolved).
  Torsten will add her to the GitHub repo (Q16 stays open until then).
- Branch protection is not needed (Q17 resolved): the `pre-push` hook and the CI branch guard are enough.
- Implementation starts with W1 (plan §5): project scaffold, artefact schema v0, `LLMClient`.

## W1 progress (same day)

- **Spike A: go.** LangGraph `interrupt` + `SqliteSaver` + resume through FastAPI/HTMX/SSE works; a server
  restart in the middle of the P1 review gate loses nothing (tested in `test_restart_resumes_from_checkpoint`
  and by hand in the browser).
- **RequirementsAgent design choice:** the LLM answers in a domain-shaped JSON (requirements, rules, glossary
  with its own keys), and code builds the `ModelPatch`. Reason: a flash model is more reliable with plain
  domain JSON than with patch syntax and `$handles`; wrong references are dropped and shown as warnings.
  Spike B (patch validity rate with the real model) still needs the lab key.
- PRs: #2 schema v0, #3 LLMClient, #4 P1 end to end (stacked in that order).

## Spike C result (same day): GO

Question (plan §5 W1): can PlantUML put clickable ID links on classes **and sequence messages** in SVG?

- **Yes** — with PlantUML 1.2026.9 (pinned, local jar) and the built-in **Smetana** layout, so no Graphviz
  is needed anywhere (developer machines, CI, Docker). Clicks on a sequence message, an operation and an
  `alt` guard resolved to `#MSG-001`, `#OP-001`, `#BR-001` in the browser.
- **Three traps found and handled** (details in `docs/code-structure.md` → `src/env/render`):
  1. A trailing `[[#ID]]` on members/messages prints a stray "#ID" text → use `[[#ID label]]`.
  2. `]` and `{…}` inside a label break or silently drop text (`list[Room]`, `{static}`) → HTML entities.
  3. `skinparam hyperlinkUnderline false` crashes class diagrams (NPE) → hide underlines with CSS.
- Cost: ~1 s JVM start per diagram → SVGs cached by content hash. A persistent PlantUML process is a W2
  option if re-rendering all views after a change feels slow.
- Renderers for use case and class diagrams done (golden files + real-render tests). Owner per plan is
  Valeria; she should review the visual style before the remaining renderers follow the same pattern.
