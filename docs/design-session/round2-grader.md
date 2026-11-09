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
- *JSON patches:* flat `add/update` ops on 1–2 collections are fine. Patches with temp handles (`$c1`), nested sequence fragments, cross-collection links and ID references are where a flash model fails: hallucinated IDs, wrong collection names, partial output. Expect 20–40 % first-try validation failures on design patches. Measure this in W1, not W3.
- *PlantUML:* rendering it deterministically from the model is the right call. It avoids the flash model's weakest output entirely. Keep it.
- *Design quality:* generic CRUD services, anaemic entities, "Manager" classes. An LLM critic running on the same model as the designer catches little. The value comes from the deterministic rules.
- *Tests:* pytest from Given/When/Then plus a signature stub works well. Fixtures, DB setup and async code do not, so the `conftest` template is mandatory.
- *Method bodies:* fine at one class per call.

**Cut or simplify, in this order (cut first at the top):**
1. **TypeScript adapter and the TS gateway** in the large showcase. Make the large showcase all-Python (2 services + external API + SSE/polling). A second language earns nothing under C1–C7. ADR 0003's "at least one more adapter" should become "interface ready, Python only; LLM-fallback extraction demonstrated once".
2. **Round-trip PlantUML parser.** Support class diagrams only, or none at all: an edit in the UI goes to the LLM, which turns it into ops shown in the diff dialog. That still satisfies P3.
3. **Three-way baseline + rename scoring (Levenshtein/Jaccard/fingerprint) + MOVED + drift benchmark of 30 edits.** Keep a two-way diff against the last approved model plus fingerprints to protect hand edits. Use the LLM for ambiguous renames. Only do the benchmark if W4 has slack.
4. **Own AST mutator, per-REQ mutation score, oracle-quote substring validator.** Keep the curated demo mutants. Run `mutmut` once for the report.
5. **Docker sandbox runner.** A stripped-env subprocess is enough. Say so.
6. **Router LLM, BudgetGuard reading OpenRouter credit, `Send` fan-out, checkpoint forking by name.** Use buttons and slash commands, a token ledger, a sequential loop, and `make demo-reset` from saved git states.
7. **Model breadth.** Cut `CommPath`, `Interface`, `Constraint.forbids`, and activity diagrams for the small showcase. Freeze the schema on **20 Nov**, not 25 Nov.
8. **Runtime conformance (`sys.setprofile`).** Already marked "could". Delete it.
9. **UI:** no CodeMirror, no alternative-design side-by-side, no snapshot button.

**Do not cut:** gates + diff dialog, ID-based model + deterministic renderers, the trace graph + C5 navigation, the skeleton-then-bodies code generation, tests from ACs with the code firewall, Python drift detection with both repair directions, the replay cache + ledger.

**Reconcile now, because the proposals contradict each other:** the op schema (three variants), ID format (`CLS-001` vs `CLS-Booking` vs `CLS-03`), whether tests are written before code (testing proposal) or after it (orchestration graph), `ast` vs tree-sitter for Python (ADR 0003 says tree-sitter), the medium-showcase rules (2 h vs 3 h) and the demo CR (24 h cancellation vs waitlist).

## 3. What will not impress us

- **"Not a fixed script" (C4).** A hard-coded P1→P6 LangGraph pipeline in which each node makes one prompt → JSON call *is* a fixed script with prompts. Calling it "deterministic orchestrator, by design" is defensible only if some agents visibly **decide**. Fixes:
  - Give **FailureAnalyst, DriftRepairer and Architect real tool loops**: `read_element`, `query_trace`, `run_consistency_check`, `render_view`, `run_tests(select)`. The agent chooses which tools to call and when to stop, within a budget.
  - Expose the artefact store and test runner as **one MCP server**, so the agents and an external client (Codex or Claude Code) use the same tools. That takes about a day and answers C4's "skills or tools (MCP)" line directly.
  - Show **two CRs taking different paths** live.
- **A REPLAY-heavy demo.** Graders remember "loaded checkpoint" more than they remember the badge. The brief says a recording is only a fallback. Run **the P7 requirement change live**, on the small showcase if the medium one is too slow. Replaying design generation is acceptable. Replaying the propagation is not.
- **Feature lists without failure numbers.** "Mutation score, drift benchmark, 4+1 views" impresses less than "the critic found 3 of 11 seeded design flaws, and here is why it missed the rest".
- **A large showcase that is simply missing.** It has to exist end to end, with a failure table. A half-built 3-service design without a deployment fails C6.
- **The same model critiquing itself** while being called "independent review". Be honest that the independence comes from the rules plus information barriers, not from a second model.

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

- **MCP / tools (C4, §6):** none of the proposals mention MCP.
- **P7 "bug report" as an input type:** it appears as a CR kind but has no flow and no demo. One showcase CR should be a bug report.
- **"At least one maintenance change" per showcase,** with the CR file, the diffs and green tests committed in the repo. The current plan only covers the demo CR.
- **C2 "one change of each kind" on one showcase:** requirement and code are planned, the design change is in the P3 segment. Label all three explicitly as C2 in the demo.
- **C7 "comment on quality":** no rubric and no human assessment of requirements precision or UML meaning. Add a quality table per showcase.
- **"Explain where sync fails":** only the consistency proposal covers this. Each area needs its own "where it fails" list for the report.
- **NFR-03, "no single fragile API key":** the key is limited to one model. Decide on an Ollama fallback or document the risk, and ask the instructors on 10 Nov.
- **The medium web front end is outside UML.** That is a hidden drift area. Model it as a component or declare it out of scope.
- **Testing the environment itself:** no proposal has a test suite for renderers, the patch applier or drift detection. An SE course will ask about it.
- **Report:** the AI-tool log per interaction mode (prompting, completion, agentic) for *building* the environment is not wired into the plan. Each person needs separately owned areas so the reflections differ.
- **"Discuss / request an alternative" on a diagram:** listed as a UI scope cut. P2 requires it, so keep at least the text version.
- **Timing:** Q&A time is unknown, so rehearse to 11:00.

## 6. Five things that would set this group apart

1. **A live, data-driven change propagation:** two CRs (a requirement change and a code bug) take visibly different paths through the graph, with the "touched X / checked-unchanged Y / hand edits preserved Z" numbers, run **live**.
2. **Requirement → diagram → code → test navigation in both directions with one click,** with REQ badges turning red during the injected-bug demo.
3. **Agents with real tool loops behind an MCP server** that we also used ourselves while developing with Codex. This "dogfooding" answers C4 and feeds the report reflection.
4. **An honest failure and cost table** for small, medium and large: tokens, validation retries, critic catches and misses, drift findings missed, what broke and why. Graders reward clear limits more than features.
5. **Measured quality instead of claimed quality:** generated UML compared against a course reference solution (VeloCity or Lakeside as the medium showcase), and a non-curated mutation score. Few groups will have numbers.
