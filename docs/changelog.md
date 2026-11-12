# Changelog

> **Generated** by `python scripts/changelog.py` from the git history — do not edit by hand.
> Who = git author (+ co-authors) · What/where = `type(scope)` · Why = commit body ·
> Refs = requirement / ADR / issue · AI tool = `AI-Tool:` trailer. Convention: [CONTRIBUTING.md](../CONTRIBUTING.md).

## Statistics

| Author | Commits |
|---|---|
| Torsten Schmälzle | 22 |

| AI tool (mode) | Commits |
|---|---|
| Claude Code (agentic) | 6 |
| no AI tool declared | 16 |

## 2026-W46

| Date | Who | What (where) | Why | Refs | AI tool | Commit |
|---|---|---|---|---|---|---|
| 2026-11-12 | Torsten Schmälzle | **docs**(adr) accept ADRs 0002 and 0007-0012 after Valeria's agreement | Valeria agreed to the implementation plan and the proposed ADRs, so the build can start on decided ground. Branch protection was ruled out as unnecessary (hooks + CI guard suffice). | ADR-0002, ADR-0007, ADR-0008, ADR-0009, ADR-0010, ADR-0011, ADR-0012, Q14, Q1b, Q17 | Claude Code (agentic) | [`28d425b`](https://github.com/torstenschmaelzle/coding_with_ai_env/commit/28d425b272d6f40bfe841302f88181f9cd0b6eca) |
| 2026-11-12 | Torsten Schmälzle | **fix**(scripts) read changelog trailers only from the last paragraph | A body line "tool: branch + PR per topic" was parsed as a trailer and silently dropped from the why column. Git itself only treats the final paragraph as trailers; the changelog now does the same. | ADR-0012 | Claude Code (agentic) | [`9109630`](https://github.com/torstenschmaelzle/coding_with_ai_env/commit/910963031d6ccb5d9957e05f51350c0794322396) |
| 2026-11-12 | Torsten Schmälzle | **fix**(scripts) normalise author names and skip changelog commits | Dogfooding showed two problems: this clone wrote "torstenschmaelzle" instead of "Torsten Schmälzle", splitting one person in two in the statistics; and a changelog commit can never list itself, so --check was always stale. .mailmap + %aN fix the first, skipping docs(changelog) commits fixes the second. | ADR-0012 | Claude Code (agentic) | [`edf0ef8`](https://github.com/torstenschmaelzle/coding_with_ai_env/commit/edf0ef898ab87cbbc1a4bd26579590b33e98b3bc) |
| 2026-11-12 | Torsten Schmälzle | **docs**(requirements) align stale docs with plan, NFR-03 uses lab key | Several docs contradicted the implementation plan (7-agent architecture, old layout, showcase placeholders); NFR-03 required a second provider the instructors do not allow. We use the lab's OpenRouter key only. | NFR-02, NFR-03, ADR-0004, ADR-0008, ADR-0011, Q13, Q16, Q17 | Claude Code (agentic) | [`9b8d491`](https://github.com/torstenschmaelzle/coding_with_ai_env/commit/9b8d491e902f88ee9cf3d1751c1496af80ad9b35) |
| 2026-11-12 | Torsten Schmälzle | **docs**(process) add contributing guide, ADR 0012, templates and CI | Defines how every change records what, where, who, why and which AI tool: branch + PR per topic, commit trailers, hooks, PR template, CI jobs, and the GitHub labels/milestones script. Proposed until Valeria agrees (Q14). | ADR-0012, ADR-0001, Q14 | Claude Code (agentic) | [`6b6f5ba`](https://github.com/torstenschmaelzle/coding_with_ai_env/commit/6b6f5ba02a533f748834ad4db491012ddb6f757b) |
| 2026-11-12 | Torsten Schmälzle | **feat**(scripts) add commit lint, changelog and traceability generators | Conventions alone did not hold: all commits so far went to main without reasons. Machine-checked trailers make who/what/why/AI tool queryable, and generated tables cannot drift from git and code. check_docs now also checks discussion index, requirement IDs and code-structure coverage. | ADR-0012, C4, C5 | Claude Code (agentic) | [`06b0878`](https://github.com/torstenschmaelzle/coding_with_ai_env/commit/06b0878b9e57bbedc573d01cda760266a1124e75) |
| 2026-11-09 | Torsten Schmälzle | *legacy* Design session synthesis: implementation plan, ADRs 0007-0011 (proposed), session log, docs updated | — | — | — | [`e10f23b`](https://github.com/torstenschmaelzle/coding_with_ai_env/commit/e10f23bc92fb6d4832e51a614f1c6430cb540698) |
| 2026-11-09 | Torsten Schmälzle | *legacy* Design session round 2: grader review | — | — | — | [`c003f42`](https://github.com/torstenschmaelzle/coding_with_ai_env/commit/c003f4275856bbc8f3f0ca50c1c186537ab5d098) |
| 2026-11-09 | Torsten Schmälzle | *legacy* Design session round 2: grader review (in progress) | — | — | — | [`0de03b1`](https://github.com/torstenschmaelzle/coding_with_ai_env/commit/0de03b1698eb972bafabf82dc107957d66ea9841) |
| 2026-11-09 | Torsten Schmälzle | *legacy* Design session round 2: cross-reviews (orchestration, consistency, testing/deploy, UX) | — | — | — | [`22724b8`](https://github.com/torstenschmaelzle/coding_with_ai_env/commit/22724b82973d7ede5a27773bdeabaa993620ab06) |
| 2026-11-09 | Torsten Schmälzle | *legacy* Design session round 2: artefact model cross-review | — | — | — | [`518e0e1`](https://github.com/torstenschmaelzle/coding_with_ai_env/commit/518e0e13c9cdc3a3afb13c2a6f63f8c339fa875b) |
| 2026-11-09 | Torsten Schmälzle | *legacy* Design session round 1: orchestration proposal | — | — | — | [`dc42bba`](https://github.com/torstenschmaelzle/coding_with_ai_env/commit/dc42bba02315585eddfae58379fac8aef415280a) |
| 2026-11-09 | Torsten Schmälzle | *legacy* Design session round 1: UX/demo proposal | — | — | — | [`fe907bf`](https://github.com/torstenschmaelzle/coding_with_ai_env/commit/fe907bf1ffe355db16f73b763ee42b4363028c5d) |
| 2026-11-09 | Torsten Schmälzle | *legacy* Design session round 1: consistency/drift proposal | — | — | — | [`24cd92e`](https://github.com/torstenschmaelzle/coding_with_ai_env/commit/24cd92e6c0978a012cc68cb0e4066cfc32d0ac2c) |
| 2026-11-09 | Torsten Schmälzle | *legacy* Design session round 1: artefact model proposal | — | — | — | [`f96ab33`](https://github.com/torstenschmaelzle/coding_with_ai_env/commit/f96ab333c440fce536db6f0186b121e4ded5862b) |
| 2026-11-09 | Torsten Schmälzle | *legacy* ADR 0006: design model as source of truth, PlantUML round-trip editing | — | — | — | [`8dd5782`](https://github.com/torstenschmaelzle/coding_with_ai_env/commit/8dd5782798fc3bf98743b06d15d3e776e9818afa) |
| 2026-11-09 | Torsten Schmälzle | *legacy* ADR 0005 Python + LangGraph; artefact catalogue (4+1 views); UML decisions Q5a-f; SE baseline in brief | — | — | — | [`bfa24d8`](https://github.com/torstenschmaelzle/coding_with_ai_env/commit/bfa24d86e998195643c4de0d85032882e610c89d) |
| 2026-11-09 | Torsten Schmälzle | *legacy* ADR 0004: DeepSeek via OpenRouter; .env.example; partner Valeria; framework discussion | — | — | — | [`6e2a770`](https://github.com/torstenschmaelzle/coding_with_ai_env/commit/6e2a7703bb93f3ba5bad210c15a0e41111cdeb2d) |
| 2026-11-09 | Torsten Schmälzle | *legacy* Docs infrastructure: docs home, environment requirements v0.1, traceability, roadmap, demo plan, glossary, issue templates, CI docs check | — | — | — | [`0e84b62`](https://github.com/torstenschmaelzle/coding_with_ai_env/commit/0e84b62e5b0f356cf4961eb0701dcc0eb10cafd4) |
| 2026-11-09 | Torsten Schmälzle | *legacy* ADR 0003: multi-language support via language adapters | — | — | — | [`a44efda`](https://github.com/torstenschmaelzle/coding_with_ai_env/commit/a44efda910e5dc303e864a5499d84bf2fdaeeed2) |
| 2026-11-09 | Torsten Schmälzle | *legacy* Discussion: multi-language support via language adapters (Q9) | — | — | — | [`4986435`](https://github.com/torstenschmaelzle/coding_with_ai_env/commit/4986435dac3d8fe8665767fac46314def4ecdf2b) |
| 2026-11-09 | Torsten Schmälzle | *legacy* Kick-off: repo skeleton and documentation structure (ADRs, discussion log, architecture, code structure, report notes) | — | — | — | [`2607e68`](https://github.com/torstenschmaelzle/coding_with_ai_env/commit/2607e680a2307aba942f4b0e9bc73144f1b36495) |
