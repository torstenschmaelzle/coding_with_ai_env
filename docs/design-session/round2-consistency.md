# Design Session Round 2 — Consistency, Drift & Change Propagation (cross-review)

> **Status:** proposal (round 2). Reviews the round-1 proposals for orchestration, artefact model, testing/deployment and UX/demo against [round1-consistency](round1-consistency.md). There is one resolution per conflict.

## 1. Agreements (adopted as-is)

- **Artefact model:** `Op` / `ModelPatch` with `$handle` temp IDs. IDs are assigned by code, with tombstones. `BusinessRule` (BR-) is first-class, so Lakeside rule 1 becomes an ID check. `LinkType` includes `implements` / `verifies` / `deploys`. Structural links are derived and `trace.json` is only an export. `CodeSymbol` carries the dual evidence (comment + name). Comments carry only the most specific ID. My "design ← code" repair is a `ModelPatch(agent="drift", origin="adapter")`, with no separate op type.
- **Orchestration:** deterministic nodes `detect_drift`, `compute_impact`, `check_consistency` and `verify`. `ChangePlanner` handles ordering and `dispatch` routes on `scope`. `DriftRepairer` is an LLM agent, called once per cluster. Drift must be empty right after P4, which is design-by-construction.
- **Testing:** the **deployment-drift** idea (compose YAML is parsed back and diffed against NOD/ART/CPA) goes into `detect_drift` as finding kinds `DEPLOY_SERVICE_*`, `DEPLOY_PORT_CHANGED`. Also adopted: the `@pytest.mark.tc` → JUnit mapping (my `run_tests(select=…)` re-runs only suspect tests), the `REMOVE_CALL` mutant, and `demo check`.
- **UX:** the drift view with **[Update design from code] [Update code from design] [Ignore + note]** per row, ⚠ stale on the stepper, one diff dialog everywhere, and `data-trace` navigation. Additions from my side: the row comes **pre-selected** with the three-way direction, `CONFLICT` rows have no default, and *Ignore + note* stores an `AcceptedDeviation` (finding signature + note) so the finding does not come back on every check.

## 2. Conflicts and resolutions

**R1 — Who owns impact analysis.** The work is split into three layers with three distinct status words.
- The *artefact model* owns the graph primitives `TraceGraph.trace_down/trace_up`.
- *Consistency* (me) owns `compute_impact(seeds, kind) -> ImpactSet`, which holds the propagation semantics: full closure downstream, **one hop** upward for code and design edits, tests as leaves, a reason per element, and orphans reported.
- *Orchestration* owns `ChangePlanner` (it groups the `ImpactSet` into ordered steps) and `dispatch`. `TraceGraph.impacted()` from orchestration's assumptions is **dropped** in favour of `compute_impact`.

The status words: an element is `suspect` inside an `ImpactSet`, it is `proposed` as approval status once a patch touches it (artefact model), and a phase is `stale` in `EnvState`. They are layered and do not duplicate each other.

**R2 — Baseline snapshot vs git commit per approval.** These are the same storage but not the same moment. Not every approval commit is in sync: after the design gate is approved, the code is deliberately behind. So: **baseline = the latest git tag `sync/NNN`**, which the `verify` node sets only when drift is clean and tests pass. The design at baseline is `git show sync/NNN:model/model.json`. The code at baseline is extracted from that tree. `.sync/baseline.json` (structure plus fingerprints) is only a **cache keyed by commit hash**. "Code now" is the working tree, so uncommitted hand edits are found.

**R3 — `ast` vs tree-sitter.** I propose adding this amendment to ADR 0003:

> **Amendment 1 (2026-11-xx).** Each adapter chooses its own parser behind the `LanguageAdapter` interface. The **Python adapter uses the standard-library `ast` and `tokenize`** (exact spans, annotations and decorators; no grammar dependency; the same module the mutation tester uses). **tree-sitter is used for languages without a usable parser in Python**, starting with the TypeScript adapter (`tree-sitter-typescript` plus `.scm` query files). The core still never imports adapter internals. The deterministic/LLM split (ENV-65) is unchanged.

**R4 — One demo, one showcase (room booking), 12 minutes.** First, the business rules must be identical across all proposals: **max 3 h** per booking (UX) replaces testing's "max 2 h", and the **cancellation window ≥ 24 h** is **BR-001**. The C2 changes all have to happen *after* P4, because only then does a change reach code. The three demo slots are:

| Slot (UX script) | Content | Criterion |
|---|---|---|
| 3:30–5:15 P3 | Chat "cancellation ≥ 24 h". BR-001 appears in the activity guard, the state transition and the sequence self-message. All three views re-render and L1 passes | P3 consistency (not C2) |
| 6:45–8:15 P5 | Mutant `>=`→`>` on the BR-001 check. TC-07b goes red, the analyst explains, the fix is applied, all green. Testing's `demo check` and pre-verified mutant are adopted | C7 |
| 8:45–9:30 P7a **code** | Live hand edit: rename `room_id`→`room`, add `notes`, delete the `repo.save()` call. **Check drift** gives 3 findings (1 *rename*, not delete+add; 1 added attribute; 1 `SEQ_CALL_MISSING` ERROR). Chosen repairs: design←code, design←code, code←design. Fully deterministic except the body of one call | C2 |
| 9:30–10:00 P7b **design** | Rename `cancel()`→`cancel_booking()` in the class PlantUML. The parser produces a patch, the class diagram and SEQ-03 change together (same OP ID), the code and the caller rename are deterministic, and 2 suspect tests are re-run green. **No LLM call** | C2 |
| 10:00–10:45 P7c **requirement** | CR "waitlist when room is full". The live impact preview is deterministic. The propagation result is pre-run and announced (`STAGE=cr01`, recorded on the state *after* 7a/7b). The CR-01 panel shows "updated: 1 REQ, 1 UC, 2 classes, 1 SEQ, 3 symbols, 2 tests · untouched: 41 · **hand edit `notes` preserved**" | C2 |

7a+7b+7c fit in UX's existing 2:00 slot. The P4 and P6 cuts in the UX script stay the buffer.

**R5 — Drift benchmark.** This is a **should** for week 3, scoped to the room-booking showcase. It consists of 20 seeded edits as **parametrised pytest cases in the environment's own test suite**: renames, adds, deletes, signature changes, rename+signature, removed calls, `setattr`, and 2 compose edits. Each case asserts *detected / kind / suggested direction*. The same suite gives the report table (deterministic vs LLM fallback) and the regression tests AGENTS.md asks for. The LLM pass 4 is measured only if it exists.

**R6 — Small interface fixes (to the artefact model owner).**
- (a) `SYM-py:qualname` does not match the `ID` regex. Either allow a `SYM-` pattern or keep SYM out of `ID`.
- (b) Adapter output has no IDs yet. Allow `id: ID | Handle` (`$code:<qualname>`) on `Attribute` / `Operation` / `DesignClass` when `origin="adapter"`.
- (c) The ID examples vary across the proposals: UX uses `CLS-Booking`, testing uses `TC-017`. **The artefact-model scheme wins** (`CLS-001`, `TST-001`).
- (d) `DriftRepairer`: structural repairs are **deterministic** (`repair_ops(finding, direction)`). The agent only writes method bodies (code←design) and suggests descriptions and REQ links (design←code). It never decides direction.

## 3. Scope reality check (2 students, about 4 weeks)

**Minimal drift and propagation that still wins C2:**
- Python adapter (`extract_structure`, `extract_calls`, `locate`)
- matching passes 1–3, three-way classification against the `sync/` tag
- A20 report, design←code as a ModelPatch, code←design for renames, signatures and new skeleton members
- body protection via fingerprints, `compute_impact`
- rules L1, L2, L4, L5 and COV, plus the static sequence-call check

Everything else is optional. Estimate: about 9 person-days, owned by one person, with Valeria doing tests and deployment, which includes the compose extractor.

| Week | Deliverable (done = test passes on the room-booking fixture) |
|---|---|
| W1 (9–15 Nov) | `adapters/base.py` contract frozen. Python `extract_structure` + trace comments + fingerprints. Diff passes 1–2. Rules L2/L4/L5/COV on hand-written model JSON |
| W2 (16–22 Nov) | Rename pass 3. `sync/` baseline + three-way classification. `DriftReport` JSON + A20 render. design←code patch. `compute_impact`. `extract_calls` + `SEQ_CALL_MISSING` |
| W3 (23–29 Nov) | code←design: span-based rename/signature edits, `insert_member`, protection rule. Integration with `dispatch`/`verify`. Compose drift hookup. Benchmark suite. Record `STAGE=cr01` |
| W4 (30 Nov–6 Dec) | Freeze on 2 Dec. Bug fixes, rehearsal, numbers for the report. Stretch (only if green): TS adapter `extract_structure` via tree-sitter. Otherwise the large showcase's TS service uses LLM extraction, which is honest ENV-65 evidence |

**Cut (in this order):** runtime conformance, `MOVED` detection, LLM rename pass 4 (the ambiguous band goes to the developer), the TS adapter, conflict-specific UI (show a conflict as two rows).
**Never cut:** three-way direction, rename detection, protection of hand edits, impact preview, the post-change `verify`.

## 4. Interface contract (my area)

| Function / type | Module | Signature | Det.? | Called by |
|---|---|---|---|---|
| `LanguageAdapter` | `adapters/base.py` | `extract_structure(root)->CodeStructure`, `extract_calls(root, ops)->list[CallSite]`, `locate(root,id)->SourceLoc`, `replace_symbol/insert_member(...)->FilePatch`, `scaffold`, `run_tests(root, select)->TestRunResult`, `deploy_template` | yes | code/test/deploy nodes, drift |
| `CodeStructure` | `adapters/base.py` | `classes, symbols: list[CodeSymbol(+fingerprint)], associations, imports, unparsable, confidence` | — | drift, code-map (A15) |
| `detect_drift` | `consistency/drift.py` | `(model, adapter, root, baseline_ref="sync/latest") -> DriftReport` | yes (+ optional LLM pass 4) | orchestration node, UI button |
| `DriftReport` / `DriftFinding` | `consistency/drift.py` | `kind, severity, design_id, code_symbol, side: design_ahead\|code_ahead\|conflict\|converged, confidence, evidence, suggested_direction` → `Finding` | — | UX drift view, A20 |
| `repair_ops` | `consistency/repair.py` | `(finding, direction) -> ModelPatch \| list[FilePatch] \| NeedsAgent` | yes | DriftRepairer, `dispatch` |
| `compute_impact` | `consistency/impact.py` | `(seeds: list[ID], kind: req\|design\|code\|bug) -> ImpactSet{suspect: dict[ID, Reason], by_layer, orphans}` | yes | ChangePlanner, UX impact preview |
| `check` | `consistency/rules.py` | `(model) -> list[Finding(rule, severity, element_ids, source="rule")]` | yes | `check_consistency`, DesignCritic input |
| `mark_sync` | `consistency/baseline.py` | `(repo) -> tag` (only when drift is clean and tests are green) | yes | `verify` |
| `AcceptedDeviation` | model (artefact area) | `finding_signature, note, by, date` | — | drift (suppression) |
