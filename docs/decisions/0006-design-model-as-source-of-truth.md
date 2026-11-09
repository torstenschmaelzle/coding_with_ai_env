# 0006 — Structured design model as source of truth; PlantUML as rendered, round-trip-editable view

- **Status:** Accepted
- **Date:** 2026-11-09
- **Deciders:** Torsten
- **Discussion:** [2026-11-09 kick-off](../discussions/2026-11-09-kickoff.md) (Q5a–Q5f)
- **Affects criteria:** C2, C3, C5, C7; ENV-20–24, ENV-63–65

## Context

P3 requires changes to update *all* diagrams consistently; P7 requires detecting drift between diagrams
and code. C3 asks for editable artefacts. We need one representation that agents, checks, the UI and
the code adapters all work on.

## Options considered

1. **Structured model (JSON / Pydantic) is the truth; PlantUML is rendered from it.** Each element exists
   once with an ID; diagrams reference elements by ID; checks run on objects.
2. **PlantUML files are the truth; a parser reads them.** Hand-editable, one format; but the full PlantUML
   syntax and LLM variation make parsing fragile, and cross-diagram references are name strings.

## Decision

Option 1, with round-trip editing:

- **Q5a Notation:** PlantUML (covers use case, class, sequence, activity, state, component, deployment, package).
- **Q5b Source of truth:** a Pydantic design model per showcase, stored as JSON. Renderers produce
  **canonical** PlantUML (one fixed style) per view.
- **Q5f Editing:** three paths — (1) chat → agent edits the model; (2) the developer edits the canonical
  PlantUML in the UI → our parser (canonical subset only; class, use case, sequence first) produces a
  model diff → developer confirms → all views re-render; (3) if the edit is outside the parsable subset,
  an agent translates it into model operations, shown for confirmation.
- **Q5c Two class-diagram levels:** domain model (analysis, lecture style: concepts, attributes,
  associations, multiplicities) and design class diagram (types, operations, visibilities) — the latter is
  the contract with the code.
- **Q5e IDs:** every model element has a stable ID; trace links live in the model/`trace.json`; IDs appear
  as stereotypes/notes in diagrams where useful and as `# trace: <ID>` comments/docstrings in generated code.
- **Q5d Diagram set per size:** see artefact catalogue; decided per showcase in the design session.

## Consequences

- One renderer per diagram type (8) and one canonical parser for the hand-edited subset.
- Agents output JSON validated against the schema (retry on validation error) — slightly more tokens than PlantUML.
- Consistency rules, coverage, impact analysis and drift detection are plain Python over model objects.
- The language adapters (ADR 0003) extract code into the same model types → drift = model diff.
