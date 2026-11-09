# Round 2: Grader / red-team review

> Role: strict grader (Salvaneschi / Di Grazia view) plus a skeptical senior engineer. Input: assignment PDF, agents lecture, brief, ADRs 0003–0006, env requirements, artefact catalogue, all five round-1 proposals. Status: review, not a decision.

## 1. Predicted scores (Swiss 1–6)

"As proposed" means everything in round 1 gets built. "Realistic" means what two students with other courses will actually finish if nothing is cut now.

| | As proposed | Realistic, no cuts | Single biggest weakness |
|---|---|---|---|
| **C1** Phases beyond coding | 5.5 | 4.5 | In the demo, design and code are pre-run, so the phase *connection* is asserted rather than shown live |
| **C2** Alignment under change | 5.5 | 4.0 | The requirement-change propagation, the most important C2 evidence, is **pre-run** in the UX script (8:45–10:45). Three incompatible `ModelOp` schemas across the proposals |
| **C3** Usability | 5.0 | 4.5 | 7 tabs × 5 sub-tabs × gates × chips × badges for one user. Gate fatigue. HTMX + SSE + LangGraph interrupts is the riskiest integration and is untested |
| **C4** Agent architecture | **4.5** | **4.0** | Most "agents" are single JSON calls with `tools: none` inside a deterministic state machine. That matches the lecture's description of a workflow, not an agent. **No MCP anywhere** in five proposals, although the brief names it twice |
| **C5** Dev ↔ code connection | 6.0 | 5.0 | Strongest area. Risk: clickable SVG IDs on sequence messages may not render, and then the demo walk breaks |
| **C6** Showcases & scalability | 4.5 | 3.5 | The large showcase (3 services, a TS gateway, a real-time feed, an external API) will not reach "deployed + tested + maintenance change". Medium and large each also need a CR with all its artefacts in the repo |
| **C7** Artefact quality | 5.5 | 4.5 | Quality is measured by our own rules, which score form, not meaning. A flash model's class designs will be generic. Nobody compares the generated design against a reference solution |
| Presentation | 5.0 | 4.0 | 9 segments in 12 min, and about 40 % of the demo is REPLAY or pre-run |

## 2. Overengineering and feasibility (blunt)

Capacity: 2 people × 4 weeks, alongside other courses, is about **20–25 focused person-days**. The testing proposal alone estimates 10.5 days. Adding up all five proposals gives **60–80 days**. This plan cannot be delivered as written.

**DeepSeek V4.1 Flash reality check**
- *JSON patches:* flat ops are fine. Temp handles (`$c1`), nested fragments and cross-collection IDs are where a flash model fails: hallucinated IDs, wrong collections. Expect 20–40 % first-try failures on design patches. Measure in W1.
- *PlantUML:* rendering it deterministically from the model is the right call. Keep it.
- *Design quality:* generic CRUD, anaemic entities, "Manager" classes. The same model acting as critic catches little. The value is in the deterministic rules.
- *Tests and bodies:* fine per class or per AC. Fixtures, DB and async are not, so the `conftest` template is mandatory.

**Cut or simplify, in this order (cut first at the top):**
1. **TypeScript adapter and TS gateway.** Make the large showcase all-Python (2 services + external API + polling/SSE). A second language earns nothing under C1–C7. Amend ADR 0003 to "interface ready, Python only, LLM fallback shown once".
2. **Round-trip PlantUML parser.** Class diagrams only, or none: edits go to the LLM, which returns ops for the diff dialog. That still satisfies P3.
3. **Three-way baseline, rename scoring, MOVED, 30-edit drift benchmark.** A two-way diff plus fingerprints to protect hand edits is enough. The LLM handles ambiguous renames.
4. **Own AST mutator and oracle-quote validator.** Keep the curated demo mutants and run `mutmut` once for the report.
5. **Docker sandbox runner.** A stripped-env subprocess is enough.
6. **Router LLM, BudgetGuard, `Send` fan-out, named checkpoint forks.** Use buttons, a ledger, a loop, and git-based `demo-reset`.
7. **Model breadth.** Cut `CommPath`, `Interface`, `Constraint.forbids`. Freeze the schema on **20 Nov**.
8. **Runtime conformance.** Delete it.
9. **UI:** no CodeMirror, no side-by-side alternatives, no snapshot button.

**Do not cut:** gates + diff dialog, the ID model + renderers, trace navigation, skeleton-then-bodies code generation, tests from ACs, Python drift in both directions, the replay cache + ledger.

**Reconcile now (the proposals contradict each other):** the op schema (3 variants), ID format (`CLS-001` / `CLS-Booking` / `CLS-03`), tests before or after code, `ast` vs tree-sitter (ADR 0003), the medium rules (2 h vs 3 h), the demo CR (24 h cancellation vs waitlist).

## 3. What will not impress us

- **"Not a fixed script" (C4).** A hard-coded P1→P6 pipeline of one-call JSON nodes *is* a fixed script with prompts. "Deterministic orchestrator by design" only holds if some agents visibly **decide**:
  - Give **FailureAnalyst, DriftRepairer and Architect real tool loops** (`read_element`, `query_trace`, `run_consistency_check`, `run_tests(select)`), with the agent choosing tools and when to stop, within a budget.
  - Expose the store and test runner as **one MCP server** for both our agents and Codex. About a day of work, and it answers C4 directly.
  - Show **two CRs taking different paths** live.
- **A REPLAY-heavy demo.** Graders remember "loaded checkpoint", not the badge. Run **the P7 requirement change live**, on the small showcase if needed. Replaying design generation is acceptable. Replaying propagation is not.
- **Feature lists without failure numbers.** "The critic found 3 of 11 seeded flaws, and here is why" beats "mutation score, 4+1 views".
- **A missing large showcase.** A half-built 3-service design without a deployment fails C6.
- **"Independent review"** when the same model critiques itself. The independence comes from rules and information barriers. Say so.

## 4. The ten hardest Q&A questions

1. **"Which decision does an LLM make in your control flow? Show me where the graph would go differently."** A strong answer names the FailureAnalyst classification routing to P1/P4/test, the ChangePlanner skipping layers, and tool selection inside loops. It admits the phase order is fixed on purpose.
2. **"Why multiple agents and not one agent with tools? You use one model."** Context isolation for budget, the test oracle firewall, least privilege, and units that can be addressed for propagation. Back it with *measured* token numbers (single agent vs split, one experiment).
3. **"What fraction of what we just saw was cached?"** Give an exact list, with the provenance badges and the live log in the repo. Say that the propagation was live.
4. **"Your tests are written by the same model that writes the code. Why should they catch its bugs?"** No access to bodies, oracles from ACs, a mutation result with *non-curated* mutants, and an example of a bug the tests missed.
5. **"I rename a method by hand and change its signature. What happens?"** Explain the classification (delete+add vs rename), the confidence, the choice of direction, the protection of hand edits, and admit this is where it fails.
6. **"How do you know the generated UML is *good*, not just consistent?"** The rules check form. Add a human review against a reference (for example the VeloCity or Lakeside solution) and a defect rate per diagram type.
7. **"A requirement changes the business logic but no structure. Does drift detection notice?"** No. Only tests derived from the updated ACs catch it. Show that case.
8. **"What breaks first when the project grows?"** Concrete numbers: tokens and failure rate per phase, context size, which view degrades, and the point where the design patch output exceeds what the flash model can produce reliably.
9. **"What stops a generated test from exfiltrating your API key or deleting files?"** A stripped env, cwd confinement, timeouts, no shell for agents, a write allowlist. Name what is *not* protected.
10. **"What would you remove if you started again?"** An honest cut list, and why (this feeds the report).

## 5. Gaps against the assignment

- **MCP (C4, §6):** none of the proposals mention it.
- **P7 "bug report":** a CR kind with no flow and no demo. Make one showcase CR a bug report.
- **A maintenance change per showcase,** with the CR file, diffs and green tests committed. Only the demo CR is planned.
- **C2 "each kind":** label the requirement, design and code changes explicitly as C2 in the demo.
- **C7 "comment on quality":** there is no rubric or human assessment. Add a quality table per showcase.
- **"Where sync fails":** only the consistency proposal covers it. Every area needs its own list.
- **NFR-03, single key:** decide on an Ollama fallback or document the risk. Ask on 10 Nov.
- **Medium web front end outside UML:** a hidden drift area. Model it or scope it out.
- **Tests for the environment itself** (renderers, patch applier, drift): missing. Graders will ask.
- **Report:** the AI-tool log per interaction mode is not in the plan. Split ownership so each person's reflection differs.
- **"Request an alternative" (P2)** is on the UI cut list. Keep at least the text version.

## 6. Five things that would set this group apart

1. **A live, data-driven change propagation:** two CRs (a requirement change and a code bug) take visibly different paths through the graph, with the "touched X / checked-unchanged Y / hand edits preserved Z" numbers, run **live**.
2. **Requirement → diagram → code → test navigation in both directions with one click,** with REQ badges turning red during the injected-bug demo.
3. **Agents with real tool loops behind an MCP server** that we also used ourselves while developing with Codex. This "dogfooding" answers C4 and feeds the report reflection.
4. **An honest failure and cost table** for small, medium and large: tokens, validation retries, critic catches and misses, drift findings missed, what broke and why. Graders reward clear limits more than features.
5. **Measured quality instead of claimed quality:** generated UML compared against a course reference solution (VeloCity or Lakeside as the medium showcase), and a non-curated mutation score. Few groups will have numbers.
