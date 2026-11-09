# Project Brief

Source of truth: *Coding with AI — Project Requirements (WS 2026)* plus the course lectures.
This file is our condensed checklist. If the PDF and this file disagree, the PDF wins — fix this file.

## 1. The task in one paragraph

Build a **multi-agent, LLM-based environment** that takes a developer from a vague description to
requirements, UML design, code, tests, deployment and maintenance. Code generation is the "body of the
bird"; we are graded mostly on the **wings** (everything before and after code). At every phase the
developer must be able to **see, discuss and change** what the system produced before it moves on.

## 2. Phases the environment must support

| ID | Phase | Must do | Our evidence (fill in) |
|---|---|---|---|
| P1 | Requirements | Turn vague description into structured requirements; **ask clarifying questions instead of guessing**; developer reviews/edits/approves | |
| P2 | Design | UML from approved requirements: use case, class, sequence/activity, component/deployment; rendered in UI; developer can ask "why?" / request alternatives | |
| P3 | Design refinement | Comment → change → **consistent update across all diagrams**; self-review (missing classes, unclear responsibilities, uncovered requirements) | |
| P4 | Code generation | From the approved design, not the description; classes from class diagram appear in code, sequence interactions visible as calls. Keep proportionate | |
| P5 | Testing | Generate tests **from requirements and design** (one per use case, sequence scenarios), run, report; explain failures, propose fix, re-run | |
| P6 | Deployment | Generated, design-consistent, working artefacts (e.g. Dockerfile + compose, start script) | |
| P7 | Maintenance | Change request / bug / new requirement propagates through **all** artefacts; **detect drift** between diagrams and code (e.g. after manual edits) and offer to fix in either direction | |

## 3. Grading criteria (equal weight)

| ID | Criterion | How to show it |
|---|---|---|
| C1 | Support for phases beyond coding, phases connected | Walk one showcase end to end: clarifying questions, diagrams, tests running, deployment artefacts |
| C2 | Alignment of artefacts under change | Demo one change of **each** kind (requirement, design, code); report explains sync and where it fails |
| C3 | Usability for programmers | Smooth live demo; report describes developer workflow and usability work |
| C4 | Agent-based architecture + documentation | Architecture section + diagram of agents and artefact flow; architecture slide; README |
| C5 | Developer ↔ generated code connection (anti-"vibe coding") | Pick one requirement and navigate requirement → diagram → code and back |
| C6 | End-to-end showcases & scalability | Live demo on ≥1 showcase, others in repo; compare small / medium / large; explain limits |
| C7 | Quality of generated artefacts | **Generated test failing on an injected bug, passing after fix**; sample artefacts with quality commentary |

Plus: presentation quality (clarity, timing, live demo, Q&A). Code generation earns no credit on its own.

## 4. Showcases (≥ 3, each: description → deployed + tested system + ≥ 1 maintenance change)

- **Small** — e.g. to-do list (CLI or simple web)
- **Medium** — several components + persistence + web front end (library / booking / expense tracker)
- **Larger** — stresses the environment (multiple services, real-time, external API, non-trivial design). It is fine if parts fail — **document what failed and why**.

## 5. Deliverables and deadlines

| Deliverable | Who | Date |
|---|---|---|
| Group composition email | Group | 14 Oct 2026 (passed) |
| Presentation + live demo, ~12 min, strict | Group | 7 or 14 Dec 2026 |
| Code: GitHub link (environment + showcases) | Group | 16 Dec 2026, 23:59 CET |
| Final report: PDF, 6 pages, A4, 12 pt Times | Individual | 30 Dec 2026, 23:59 CET |

Grade: 25 % participation, 40 % project (presentation + demo, individual grade), 35 % individual report.

> ⚠️ The older course-intro slides list different dates (code 13 Dec, report 18 Dec). The requirements PDF
> is newer but marks dates "to be confirmed" — **check the forum / lecture announcements.**

## 6. Guidelines from the lectures we follow

**UML (Fowler, *UML Distilled*; lectures "Software Design with AI", "Software Design and Deployment")**
- Use case: actors are *roles*, use cases are *verb + object*, explicit system boundary, `«include»` = always, `«extend»` = optional. Goals only, no screens.
- Activity: one start, every decision branch labelled, every path reaches an end, **unhappy paths modelled**, swimlanes = who acts.
- Class: singular nouns, labelled associations with multiplicities, enumerations for status fields. (Conceptual in the lecture; for code generation we need a design-level variant with operations — see open questions.)
- Sequence: time flows down, solid = request, dashed = response, `alt`/`loop` fragments, self-messages where business rules live.
- Component: provided (lollipop) / required (`«use»`) interfaces; wrap what you don't control behind an interface you do.
- Deployment: nodes, execution environments, artefacts, labelled communication paths; "what data crosses which border".
- **Consistency pass** (Lakeside case study) — a diagram set describes one system only if the diagrams agree:
  1. A business rule appears identically everywhere it occurs (activity guard, state-machine transition, sequence self-message).
  2. Every sequence participant exists as a component; every component runs on a deployment node.
  3. No diagram contradicts a stated constraint.
  4. State-machine states = status enumeration in the class diagram.
  5. Every use-case actor appears in the dynamic diagrams (swimlane / lifeline) or has an explicit assumption why not.
  → These rules are a natural spec for our **design-critic agent** and our consistency checks.

**Agents (lecture "AI Agents, MCP and Security")**
- An agent = instructions + tools + memory + loop. Define stopping conditions; on failure, hand control back to the user.
- Orchestration: **manager pattern** (central agent delegates via tool calls) vs **decentralized** (handoffs). Note: "often a single agent with tools is sufficient" — we must justify why we use several.
- Human-in-the-loop checkpoints, budgets/guardrails, least privilege, sandboxing (OWASP LLM06 Excessive Agency, LLM01 Prompt Injection, LLM05 Improper Output Handling).
- Use MCP for tools (filesystem, fetch, …).

**Testing (lecture "AI for Software Testing")**
- AI writes plausible, not correct code: edge cases, silent logic errors, invented APIs.
- Test = input + action + expected (arrange–act–assert); the **oracle problem** — derive expected values from requirements, not from the code.
- Coverage (`pytest --cov`), **mutation testing**, model-based testing, regression testing.

**SE baseline (our "Entwurf von Softwaresystemen" summary — private notes, not in the repo)**
- **4+1 View Model** (Kruchten): logical, development, process, physical views + scenarios → organises our generated design documents ([artefact catalogue](artefact-catalogue.md)).
- Class diagrams at three levels: **analysis** (what), **design** (how: types, visibilities, parameters), implementation (language specifics).
- OOA/OOD steps: list concepts → unify → relationships → classes/attributes → inheritance → associations → methods.
- **GRASP**: Information Expert, Creator. **SOLID**. Coupling/cohesion, SoC, information hiding, YAGNI/KISS/DRY.
- Design patterns (Adapter, Strategy, Facade, Observer, Command, State, Template Method, …) — Adapter is literally our language-adapter design (ADR 0003).
- Code/design smells, anti-patterns (God class, Big Ball of Mud), technical debt, **architecture erosion** (= what P7 drift detection prevents).
- Testing: testing pyramid, unit-test strategies, coverage, FIRST rules.
- Architectural patterns: MVC, pipes & filters, layered, client-server, microservices, event-driven, microkernel.

**SE basics**
- Functional vs non-functional requirements; ambiguity is the main requirements risk ("search" example).
- Verification vs validation. Code review checklists.

## 7. Report must reflect on

Which phases worked / failed; how requirement & design quality affected code & tests; developer-in-the-loop (worth it?);
diagram–code consistency and what broke; **which AI tools we used to build the environment, in which interaction mode, and for what**; what we'd do differently.
→ Keep [`report-notes/`](report-notes/) up to date while working, not at the end.
