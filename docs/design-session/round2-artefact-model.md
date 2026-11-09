# Round 2: Artefact Model & Traceability, cross-review

> Reviews round 1 of orchestration, consistency, testing-deployment and UX-demo against [round 1 of the artefact model](round1-artefact-model.md). Status: proposal.

## 1. Agreements: what the others assume, and whether the model satisfies it

| Assumption (who) | Satisfied? | Note |
|---|---|---|
| `ArtefactStore.load_slice(ids)` and `apply(ops, agent)` with an allowlist check (Orch) | ✔ | `apply` validates, enforces `AgentSpec.writes` by element kind and path, and writes the working tree. Commits happen separately, see C8 |
| Flat `ModelOp` and one shared op type with undo, used by the agents, the PlantUML parser and drift repair (Orch, Cons, UX) | ✔ (renamed) | See C1. Every apply stores the inverse ops, so undo works |
| `TraceGraph.impacted(seed_ids)` (Orch, Cons) | ✔ | See C2 |
| Typed links `implements`, `verifies` and `deploys`, plus closure from any ID (Cons, UX, Test) | ✔ | `GET /trace/{id}` = `TraceGraph.closure(id)` |
| Test trace tags (Test: `@pytest.mark.tc`, Cons: `mark.trace("UC-03")`) | ✔ (one choice) | See C4 |
| Approval and stale status for the stepper (UX, Orch `phase_status`) | ✔ | See C7 |
| Provenance badges LIVE / REPLAY / EDITED / ASSUMPTION (UX) | ✔ (new field) | `Element.provenance`, set by `apply` from the patch metadata (the agent result was a cache hit → `replay`, the developer edited it → `edited`, it came from an unanswered clarification → `assumption`) |
| SVG click-through `[[#CLS-003]]` (UX) | ✔ | Same mechanism as in round 1. Messages and transitions get links too. If those links don't render reliably (UX W1 spike), the sidebar list is the fallback |
| Git commit per approval, baseline = commit hash (Cons, UX) | ✔ | See C8 |
| Types usable **without IDs**, filled by the adapter (Cons) | ✔ (change) | `id` becomes optional only on objects with `origin="adapter"`. `apply` assigns IDs when an adapter element is adopted |
| Business-rule element referenced by ID in guards, transitions and self-messages (Cons, UX demo "≥ 24 h") | ✔ | `BusinessRule` `BR-` stays and is promoted to **must** |
| Instant "Why?" from `DesignDecision` (UX) | ✔ | `DEC-` with `affects`. The sidebar reads it with no LLM call |
| Structured UC flows with step IDs, Given/When/Then AC with IDs (Test) | ✔ | `FlowStep.n`, `AC-004.2` |

## 2. Conflicts and resolutions (one each)

**C1 ModelPatch vs ModelOp.** The name is `ModelOp`, kept **flat** as orchestration asked: `{op: add|update|remove|rename|link|unlink, kind, id, fields, reason}`. For an `add`, `id` is a temp handle (`$c1`). `ModelPatch` survives only as the envelope `{agent, phase, ops, provenance}`, and that envelope is exactly `AgentResult.ops` plus metadata. The UI's plain-language diff line is rendered from `reason` + op, so no extra LLM call is needed.

**C2 Where impact analysis lives.** It is **one implementation**, in `artefacts/trace.py::TraceGraph.impacted(seeds, upward_hops=1) -> dict[layer, list[Hit(id, via, edge, distance)]]`. The *policy* is consistency's (tests are leaves; a code or design edit flags upward one hop only) and is passed in as parameters. The suspect-status lifecycle is consistency's too. *Ordering and dispatch* belong to orchestration (`ChangePlanner`). Nobody else walks the graph.

**C3 BusinessRule.** It is a must-have element. `ActivityEdge.guard_rule`, `Transition.guard_rule`, `Message.rule_ref` and `Operation.rule_refs` all point to `BR-…`, so Lakeside rule L1 becomes deterministic, as consistency wants. Free-text guards with no `rule_ref` raise a warning.

**C4 TestCase ownership.** The **testing proposal's shape wins** (`level`, `technique`, `target`, `inputs`, `expected_values`, `oracle{ref, quote}`, `status`, `smoke`). Its *storage* is mine: `ProjectModel.tests` in `model.json`. There is no separate `test-plan.json` source of truth, because two truths would mean two writers. `test-plan.md` is rendered. The ID prefix is **`TC-`**, which replaces my `TST-`. The tag is **`@pytest.mark.tc("TC-017")`** only; TS uses a `[TC-017]` name prefix. `verifies` comes from the model, not from tags, so tags never go stale. The oracle-quote substring check becomes a validation rule.

**C5 Deployment elements for templates.** I extend rather than add classes. `Node.kind ∈ {device, execution_env, container, database, external}`, where `external` replaces `ExternalService`. Node gains `image`, `env: dict`, `healthcheck`, which replaces `DeploymentSpecification`. `CommPath` gains `port` and `direction`. `DeployArtifact` keeps `node` and `manifests → CMP`. Interface operations may carry `http: {method, path} | None` for the API endpoints and smoke tests. Generated deploy files get `# trace: NOD-002, ART-001` and link `deploys`.

**C6 Is trace.json generated or truth?** It is **generated**. The truth is `model.json` (structural links derived from fields, plus free links in `traces`) together with `03-code/.code-map.json`, which the adapter builds. `trace.json` is exported on every commit for the repo, the graders and the report. Every runtime consumer, including the UX `/trace` endpoint and consistency's traversal, goes through `TraceGraph`, never through the file.

**C7 Status vocabularies.** There are three distinct fields, so they don't collide:
- `Element.status ∈ {draft, approved, deprecated}`: lifecycle.
- `Element.review ∈ {None, suspect, regenerated, confirmed, rejected}`: consistency's CR states, cleared when the CR is committed.
- **View/phase status** is **derived** by `store.phase_status() -> {phase: pending|draft|approved|stale}`. It is *stale* when any element in the phase has `review=suspect`, or when an upstream commit is newer than the phase's approval commit.

Orchestration's `EnvState.phase_status` is a cache refreshed after every `apply`. The stepper reads the store.

**C8 Who commits, and when?** `apply()` writes a **validated but uncommitted** working tree, because critic loops and re-rendering need the applied draft. The `commit_snapshot` node calls `store.commit(gate, ids)` on approval, and the commit message trailers list the touched IDs. *Reject* = `store.reset()` to HEAD. The consistency baseline = the HEAD hash of the last approved sync, plus `.sync/fingerprints.json`, which is committed with it.

**C9 ID format.** Every ID is `PREFIX-NNN` with numbers from a code-assigned counter. Readable slugs such as `CLS-Booking` or `DEP-NODE-api` are not used, because renames would break them. The UI shows `ID · name`. The prefixes are fixed: `SEQ` (not `SD`), `MSG` (global, not `SEQ-03.M2`), `TC`, `NOD`, `ART`.

**C10 Adapter type names.** Consistency writes `ClassDef`/`EnumDef`. The model names are canonical (`DesignClass`, `Enumeration`), and `adapters/base.py` imports them. The adapter's `CodeStructure` reuses these classes plus `CodeSymbol`.

## 3. Scope reality check

Two people and four weeks; the demo runs on the **medium** room-booking showcase. Proposed timeline:
- **Schema v0 by Fri 13 Nov**, so everyone codes against it.
- **Freeze v1 Fri 20 Nov.** After that, only optional fields may be added, with `schema_version` + migration.

| Must (demo path) | Should | Later / cut |
|---|---|---|
| Requirement + AC, Clarification (+assumption) | GlossaryTerm (render-only) | Constraint `forbids` (L3 stays an LLM-critic job) |
| Actor, UseCase (main + alt flows) | Activity (render + L1 guard refs; edited via chat only) | Separate `Interface` element (use `stereotype=interface`) |
| DomainConcept, DomainAssociation | Constraint with a machine-readable `bound` (boundary tests) | `loop`/`opt` fragments, nesting > 1 |
| DesignClass/Attribute/Operation, Association, Enumeration | `http` on operations | Package diagram |
| **StateMachine** (Booking status, L4) and **BusinessRule** (24 h rule, L1) | Constraint text | MOVED / runtime-trace artefacts |
| SequenceDiagram with `alt` | | |
| Component, Node, DeployArtifact, CommPath | | |
| DesignDecision, TestCase, ChangeRequest, TraceLink, CodeSymbol | | |

- **Round-trip parsers:** the class diagram is a must, sequence diagrams are a should, and use case diagrams are later. Everything else is edited through chat and the LLM translator.
- **Renderers:** use case, domain, design class, sequence, state and deployment are must-have. Component and activity are should-have.

Effort: the model, store, patch apply, TraceGraph and validation take ~4 d, renderers ~3 d, and the class parser ~2 d.

## 4. Interface contract

| Class / function | Key methods / fields | File |
|---|---|---|
| `ProjectModel` + element classes | as in round 1, plus `provenance`, `review`, the C5 fields, and TestCase from the testing proposal | `src/env/artefacts/model.py` |
| `ModelOp`, `ModelPatch` | `op, kind, id, fields, reason` / `agent, phase, ops, provenance` | `artefacts/ops.py` |
| `ArtefactStore` | `load()`, `load_slice(ids, depth=1) -> Slice`, `compact_view(scope)`, `preview(ops) -> Diff+Findings`, `apply(ops, agent) -> AppliedPatch(inverse)`, `undo(applied)`, `commit(gate, ids) -> sha`, `reset()`, `phase_status()`, `history(id)` | `artefacts/store.py` |
| ID allocation | `IdAllocator.next(prefix)`; handles `$x` resolved in `apply` | `artefacts/ids.py` |
| `TraceGraph` | `build(model, code_map)`, `closure(id)`, `trace_up/down(id)`, `impacted(seeds, upward_hops)`, `coverage() -> Matrix`, `export_json()` | `artefacts/trace.py` |
| `CodeSymbol`, code-map | `SYM-<lang>:<qualname>`, `loc`, `trace_ids`, `fingerprint`; `symbol_at(file, line)` | `adapters/base.py`, `03-code/.code-map.json` |
| Validation | `validate(model) -> list[Finding]` (schema + reference checks). Rule functions are owned by consistency and registered in `consistency/rules.py` | `artefacts/validate.py` |
| Renderers | `render(view, model, highlight_ids) -> puml`; `to_svg(puml)` (local jar, hash cache) | `src/env/render/` |
| Parsers | `parse_class(puml, model) -> list[ModelOp]` (sequence parser to follow); `parse_requirements_md(md, model) -> list[ModelOp]` | `render/parse/` |

**Files per showcase:**
- `model/model.json` (truth)
- `model/patches/NNNN-*.json`
- `03-code/.code-map.json`
- `.sync/fingerprints.json`
- rendered `.puml`/`.svg`/`.md`
- `trace.json` and `traceability-matrix.md` (generated)
