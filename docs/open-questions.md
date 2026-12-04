# Open Questions

Living list. When a question is resolved, link the ADR and move it to *Resolved*.

| # | Question | Why it matters | Options on the table | Owner | Status |
|---|---|---|---|---|---|
| Q15 | Live requirement-change propagation on medium or small showcase in the demo? | Presentation honesty, time | decide after W3 timing | both | open |
| Q12 | Confirm deadlines (slides vs requirements PDF differ) | Planning | Ask on forum | | open |
| Q18 | Showcases as nested git repos (plan §3) vs. files in this repo? A nested `.git` makes our repo store only a pointer, so graders would not see the showcase artefacts | C6 needs the artefacts in *our* repo | (a) store's git dir outside the folder (e.g. `.envgit/`, git-ignored) + export history to `RUN-LOG.md`; (b) one GitHub repo per showcase; (c) flatten before submission. Proposal: (a) | both | open |
| Q16 | Valeria's GitHub username → add her as collaborator | She can't push, review or merge; no attribution possible | — | Torsten | open |
| Q19 | Accept ADR 0013 (agent output contract: domain drafts + builders, revisions as deltas)? | Shapes every W2 agent | accept / amend | Valeria | open |
| Q20 | Spike B numbers (DeepSeek first-try validity, tokens) — run `scripts/spike_b.py` on a laptop | Decides P2 call granularity | — | Torsten | open |
| Q21 | Plan §1 says IDs are "never reused"; IDs of a *discarded, never committed* draft are handed out again after reset/undo. Keep that? | Reusing keeps regenerated drafts and the replay cache stable; burning them would make every revision shift all IDs (REQ-004 in the demo) | (a) keep: never reused once committed (current code, documented in `artefacts/ids.py`); (b) counters outside the model so nothing is ever reused. Proposal: (a) | both | open |
| Q22 | Which P2 diagrams do we keep? The assignment needs use case, class, sequence/activity, component/deployment; we also generate a domain model and state machines | Review time per run vs. Lakeside L4 and the lecture's analysis/design class levels | (a) keep all, grouped (ADR 0014 order); (b) drop the domain model (fold into classes); (c) state machines only for classes with a status enum. Proposal: (a)+(c) | both | open |

## Resolved

| # | Question | Resolution |
|---|---|---|
| Q27 | Does DeepSeek V4.1 Flash call tools when a JSON schema is requested in the same call? | No — measured 1 Dec: in JSON mode it writes the tool arguments as its answer; without JSON mode it calls tools (several per round). Tool rounds run without JSON mode, then one structured answer without tools — [ADR 0018](decisions/0018-env-tools-and-tool-loop.md) |
| Q23 | Accept ADR 0014 (review one artefact at a time, change propagation via impact analysis)? | Accepted — [ADR 0014](decisions/0014-review-queue-and-change-propagation.md), merged in PR #13–#16 ([discussion](discussions/2026-12-01-w4-plan.md)) |
| Q24 | Accept ADR 0015 (only a working app is deployed, P6 repair loop, tickets for P7, reproduce-first bug fixes, typed events)? | Accepted — [ADR 0015](decisions/0015-working-deployment-tickets-and-reproduce-first.md), merged in PR #13–#16 ([discussion](discussions/2026-12-01-w4-plan.md)) |
| Q25 | Accept ADR 0016 (change sets: assess, transitive impact, fundamental → redesign of affected views, marks, diagram changes checked against requirements)? | Accepted — [ADR 0016](decisions/0016-change-sets.md), merged in PR #13–#16 ([discussion](discussions/2026-12-01-w4-plan.md)) |
| Q26 | Accept ADR 0017 (design change sets across all views, consistency pass L1/L2/L4/L5 + coverage blocking diagram approval)? | Accepted — [ADR 0017](decisions/0017-design-change-sets-and-consistency-pass.md), merged in PR #13–#16 ([discussion](discussions/2026-12-01-w4-plan.md)) |
| Q14 | Accept ADRs 0002, 0007–0012 and the implementation plan? | Accepted by Torsten and Valeria on 2026-11-12 ([discussion](discussions/2026-11-12-documentation-workflow.md)) |
| Q1b | Work split | As in [plan §5](implementation-plan.md) (part of the accepted plan) |
| Q17 | Branch protection via GitHub Pro? | Not needed — hooks + CI branch guard are enough (Torsten, 2026-11-12) |
| — | How do we document decisions? | [ADR 0001](decisions/0001-record-decisions-as-adrs.md) |
| Q1 | Who is the second group member? | Valeria |
| Q5a–f | UML notation, source of truth, class levels, IDs, editing | PlantUML rendered from a Pydantic model, round-trip editing — [ADR 0006](decisions/0006-design-model-as-source-of-truth.md) |
| Q2, Q3 | Language and orchestration? | Python + LangGraph — [ADR 0005](decisions/0005-python-and-langgraph.md) |
| Q4 | Which LLM? | DeepSeek V4.1 Flash via OpenRouter, daily budget — [ADR 0004](decisions/0004-llm-deepseek-via-openrouter.md) |
| Q6 | Artefact store + trace model? | `model.json` + git per showcase, generated `trace.json` — [plan §1–2](implementation-plan.md) |
| Q7, Q8, Q9b, Q10 | UI, code generation, 2nd language, showcases | Proposed in ADRs [0010](decisions/0010-ui-fastapi-htmx-sse.md), [0008](decisions/0008-agent-roster-and-orchestration.md) (own CodeAgent, skeleton + bodies), [0007](decisions/0007-python-ast-tree-sitter-for-others.md), [0011](decisions/0011-showcase-projects.md) |
| Q13 | Local model (Ollama) as fallback? | No — we use the OpenRouter key the lab gave us; robustness via replay cache + fallback video (NFR-03 v0.2, [discussion](discussions/2026-11-12-documentation-workflow.md)) |
| Q11 | Build on Claude Code? | Moot — own environment, DeepSeek only |
| Q9 | Target language(s) of generated software? | Multiple, via language adapters — [ADR 0003](decisions/0003-multi-language-via-adapters.md) |
