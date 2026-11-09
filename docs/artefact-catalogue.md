# Artefact Catalogue — documents the environment produces per showcase project

> **Status: DRAFT** — which documents exist, in which phase they are created, who produces them, and
> what they are traced to. Open choices are marked ❓ and listed in [`open-questions.md`](open-questions.md) (Q5a–Q5f).

## Organising idea: Kruchten's 4+1 View Model

There is no single diagram that captures a system; several views address different concerns
(SE summary §2.6). We organise the design documents of every showcase by these views, and the
consistency rules (project brief §6) are exactly the checks *between* the views.

| View | Concern | Diagrams (UML) |
|---|---|---|
| **+1 Scenarios** | What users want to achieve; ties the views together, used for validation | Use case diagram + use case descriptions |
| **Logical** | Functional structure: concepts, classes, object states | Domain model (analysis class diagram), design class diagram, state machine |
| **Process** | Dynamic behaviour: who calls whom, workflows | Sequence diagrams, activity diagrams |
| **Development** | How the code is organised into modules | Package / component diagram |
| **Physical** | Where it runs | Deployment diagram |

Two levels of class diagram (SE summary §2.1; UML lecture):
- **Domain model / analysis** — the *what*: concepts, attributes, associations, multiplicities; no types or methods (Salvaneschi's "conceptual" style). Derived from the requirements.
- **Design class diagram** — the *how*: types, operations with parameters, visibilities, interfaces. **This is the contract with the code**: code is generated from it and drift detection compares the code against it.

## Documents per showcase (`showcases/<name>/`)

| # | Artefact | Phase | Produced by | Traced to | Small | Medium | Large |
|---|---|---|---|---|---|---|---|
| A1 | `00-input/description.md` — the developer's original text, unchanged | P1 | developer | — | ✔ | ✔ | ✔ |
| A2 | `01-requirements/clarifications.md` — questions asked and answers given | P1 | requirements agent | REQ | ✔ | ✔ | ✔ |
| A3 | `01-requirements/requirements.md` — FR/NFR with IDs, acceptance criteria, constraints, out of scope | P1 | requirements agent | — (root) | ✔ | ✔ | ✔ |
| A4 | `01-requirements/glossary.md` — domain vocabulary (OOA step 1–2) | P1 | requirements agent | concepts in A6 | ✔ | ✔ | ✔ |
| A5 | `02-design/use-cases` — use case diagram + short use case descriptions (actor, pre/postcondition, main + alternative flow) | P2 | design agent | REQ | ✔ | ✔ | ✔ |
| A6 | `02-design/domain-model` — analysis class diagram | P2 | design agent | REQ, glossary | ✔ | ✔ | ✔ |
| A7 | `02-design/design-classes` — design class diagram | P2 | design agent | A6, UC | ✔ | ✔ | ✔ |
| A8 | `02-design/sequences/` — one sequence diagram per key use case | P2 | design agent | UC, A7 | 1–2 | ✔ | ✔ |
| A9 | `02-design/activities/` — workflow with decisions and unhappy paths | P2 | design agent | UC | ❓ | ✔ | ✔ |
| A10 | `02-design/states/` — state machine for entities with a status | P2 | design agent | A7 (enum) | ❓ | if status exists | ✔ |
| A11 | `02-design/components` — component (or package) diagram | P2 | design agent | A7 | ❓ | ✔ | ✔ |
| A12 | `02-design/deployment` — deployment diagram | P2 | design agent | A11 | ✔ | ✔ | ✔ |
| A13 | `02-design/decisions.md` — design decisions of the showcase with rationale (answers "why this choice?") | P2/P3 | design agent | elements | ✔ | ✔ | ✔ |
| A14 | `02-design/review.md` — design critic findings and how each was resolved | P3 | design critic | rules, REQ | ✔ | ✔ | ✔ |
| A15 | `03-code/` — source code + `code-map` (design element → file/symbol) | P4 | code agent | A7, A8 | ✔ | ✔ | ✔ |
| A16 | `04-tests/test-plan.md` — test cases with REQ/UC, input, expected result (oracle from requirements, not from code) | P5 | test agent | REQ, UC, A8 | ✔ | ✔ | ✔ |
| A17 | `04-tests/` test code + `test-report.md` (pass/fail per requirement, coverage, optional mutation score) | P5 | test agent | A16 | ✔ | ✔ | ✔ |
| A18 | `05-deploy/` — Dockerfile, compose / start script, config, run instructions, smoke-test result | P6 | deploy agent | A12 | ✔ | ✔ | ✔ |
| A19 | `06-maintenance/CR-nn.md` — change request: description, impact analysis, propagated changes, test result | P7 | change agent | everything touched | ≥1 | ≥1 | ≥1 |
| A20 | `06-maintenance/drift-report.md` — detected diagram/code mismatches and chosen repair direction | P7 | consistency agent | A7, A15 | ✔ | ✔ | ✔ |
| A21 | `trace.json` — all trace links (the traceability matrix) | all | all agents | — | ✔ | ✔ | ✔ |
| A22 | `RUN-LOG.md` — what the developer did: approvals, edits, rejections, failures (report + C6 material) | all | orchestrator | — | ✔ | ✔ | ✔ |

## Quality rules the design critic checks (draft)

From the UML lecture, the Lakeside consistency pass and the SE summary:

- **Notation**: actors are roles; use cases verb + object; classes singular nouns; associations labelled with multiplicities; every activity decision branch labelled and every path reaches an end; unhappy paths modelled.
- **Cross-view consistency** (Lakeside rules): a business rule appears identically everywhere; every sequence participant is a component and every component runs on a node; state machine states = status enumeration; every actor appears in a dynamic diagram; no diagram contradicts a stated constraint.
- **Coverage**: every functional requirement is realised by ≥ 1 use case; every use case has ≥ 1 sequence (medium/large); every design class traces to a requirement or is marked technical.
- **Design principles** (SE summary): Information Expert and Creator for placing responsibilities; SRP / low coupling / high cohesion; no God class; no cyclic dependencies between classes or packages.

These rules are also why P7 matters: **architecture erosion** (SE summary §9.8) is what happens when code drifts away from the design unnoticed — drift detection is our countermeasure.
