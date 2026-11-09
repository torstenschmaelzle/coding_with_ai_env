# 2026-11-09 — Design session (multi-agent)

**Participants:** Torsten; AI tools: Claude (orchestrating) with 6 Claude sub-agents in specialist roles.

## Context

After ADRs 0001–0006, Torsten asked for a deep design session: specialists per area of concern discussing
with each other, aiming to meet all requirements and beat the other groups, ending in an implementation plan.

## Format

- **Round 1** — five specialists wrote independent proposals: [orchestration](../design-session/round1-orchestration.md), [artefact model](../design-session/round1-artefact-model.md), [consistency/drift](../design-session/round1-consistency.md), [testing/deployment](../design-session/round1-testing-deployment.md), [UX/demo](../design-session/round1-ux-demo.md).
- **Round 2** — each read the other four and wrote a cross-review (agreements, conflicts with one resolution each, scope check, final interface contract): [orchestration](../design-session/round2-orchestration.md), [artefact model](../design-session/round2-artefact-model.md), [consistency](../design-session/round2-consistency.md), [testing/deployment](../design-session/round2-testing-deployment.md), [UX/demo](../design-session/round2-ux-demo.md). A sixth agent played **strict grader**: [round2-grader](../design-session/round2-grader.md).
- **Synthesis** — [implementation plan](../implementation-plan.md) + ADRs 0007–0011 (Proposed).

## Key outcomes

- **Conflicts resolved:**
  - one op format (`ModelPatch`/`ModelOp`)
  - numeric IDs assigned by code
  - consistency owns impact analysis, orchestration owns dispatch
  - `ast` for Python
  - `TST-` test IDs, with tests generated after P4 but without code access
  - one demo showcase with fixed rules (REQ-004, BR-002, CR-001)
- **Grader's main critique:**
  - The plan as proposed is 60–80 person-days against about 20–25 available.
  - C4 is the weakest criterion (one-shot JSON "agents", no MCP).
  - The requirement-change propagation was planned as replay.
  - Each showcase needs its own maintenance change.
  - There is no measured quality and no tests for the environment itself.
- **Adopted from the critique:**
  - 11 → 6 agents, with real tool loops via an MCP server
  - live requirement-change propagation in the demo
  - a bug-report path as the second change route
  - one maintenance change per showcase
  - the VeloCity reference comparison
  - an environment test suite
  - a concrete cut list
- **Not adopted:**
  - Making the large showcase all-Python. Torsten wants multi-language support, so TypeScript stays via the LLM-fallback adapter (cheap), and tree-sitter TypeScript becomes a stretch goal.

## Open questions

Q1b (work split), Q13 (Ollama fallback), Q12 (deadlines), and the open decisions in [implementation-plan §9](../implementation-plan.md).
