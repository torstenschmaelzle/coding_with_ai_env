# Design Session Round 1 — Consistency, Drift & Change Propagation

> **Status:** proposal (round 1), not accepted. Covers P3 cross-view consistency and P7 / C2.
> Builds on ADR 0003 (adapters) and ADR 0006 (Pydantic model as truth), which are binding.
> Decisions proposed here are marked **[D-xx]** so they can become ADRs.

## 0. Core idea in four sentences

1. Code is turned into the **same Pydantic types** as the design model (ADR 0006), so drift is a model diff.
2. Every sync point stores a **baseline** (model snapshot + per-symbol code fingerprints). We compare three versions, *baseline / design now / code now*, as git does for a merge. That tells us **which side changed**, so we can suggest the repair direction and only ask the developer when both sides changed (a conflict).
3. Change propagation is a **suspect-link traversal** over `trace.json`: a change marks downstream elements *suspect*, and each layer is cleared, either regenerated or confirmed unchanged, behind one approval gate.
4. Code changes are **symbol-level patches**. A symbol whose fingerprint differs from the baseline was edited by hand and is never overwritten without explicit confirmation.

Most groups will probably regenerate everything and diff by eye. We will show *which side changed, what is affected, and what was left alone* as numbers.

## 1. LanguageAdapter interface

**[D-01]** The Python adapter uses the stdlib `ast` (plus `tokenize` for comments), not tree-sitter. `ast` gives exact `lineno/end_lineno`, type annotations and decorators, and needs no grammar or query maintenance. tree-sitter is used for the second language only. This refines ADR 0003, and an ADR amendment would record it.

**[D-02]** The second adapter is **TypeScript** (Q9b). It gives a light toolchain (Node, `vitest`, a small Docker image), it fits a multi-service large showcase (Python API plus TS service or frontend), and TS classes/interfaces map well enough to class diagrams. Constraint: the code agent must emit class-based TS for design classes, because React function components do not map to classes. Java maps better but costs a JDK, Maven/Gradle, slow builds in the demo, and more generated boilerplate. We fall back to Java only if the large showcase is a pure backend.

```python
# src/<pkg>/adapters/base.py — the core imports only this module
class SourceLoc(BaseModel):  file: str; start_line: int; end_line: int
class CodeSymbol(BaseModel):            # wraps a model element found in code
    element: ClassDef | Operation | Attribute | EnumDef   # SAME types as design model (ADR 0006)
    qualname: str                       # "booking.service.BookingService.book"
    loc: SourceLoc
    trace_ids: list[str]                # from "# trace: <ID>" comments; [] if missing
    fingerprint: str                    # sha1 of normalised body (whitespace/comments stripped)
    visibility: Literal["public", "protected", "private"]
class CallSite(BaseModel):
    caller: str                         # qualname of enclosing operation
    callee_type: str | None             # resolved class, None = unresolved (duck typing)
    callee_op: str; loc: SourceLoc; order: int   # textual order inside caller
class CodeStructure(BaseModel):
    language: str; confidence: Literal["deterministic", "llm"]
    classes: list[ClassDef]; symbols: list[CodeSymbol]
    associations: list[Association]     # derived from attribute type hints, see table
    imports: dict[str, list[str]]       # module -> imported modules (package diagram check)
    unparsable: list[SourceLoc]         # reported, never silently dropped

class LanguageAdapter(Protocol):
    language: str; file_globs: list[str]
    def extract_structure(self, root: Path) -> CodeStructure: ...
    def extract_calls(self, root: Path, ops: list[str] | None = None) -> list[CallSite]: ...
    def locate(self, root: Path, element_id: str) -> SourceLoc | None: ...      # C5 navigation
    def render_trace_comment(self, element_id: str) -> str: ...                 # "# trace: X" / "// trace: X"
    def replace_symbol(self, root: Path, qualname: str, new_src: str) -> FilePatch: ...
    def insert_member(self, root: Path, class_qualname: str, src: str) -> FilePatch: ...
    def scaffold(self, model: DesignModel, dest: Path) -> list[Path]: ...       # skeletons with trace comments
    def run_tests(self, root: Path, select: list[str] | None = None) -> TestRun: ...  # TestRun: per-test status + trace IDs
    def deploy_template(self, model: DesignModel) -> dict[str, str]: ...        # path -> content (Dockerfile...)
    def runtime_trace(self, root: Path, test_ids: list[str]) -> list[CallEvent] | None: ...  # optional, §6
```

`FilePatch` is a unified diff, not a whole file, so the UI can show it and git can apply it.

**Python adapter.** One `ast.NodeVisitor` collects `ClassDef` (bases → generalisation/realisation; `ABC`/`Protocol` → interface; `Enum` → EnumDef), class-level annotated fields and dataclass fields, `self.x: T = …` in `__init__` (attributes), and `FunctionDef` (parameters with annotations, return type, `@staticmethod`/`@property`). A leading underscore means private. `tokenize` collects `# trace:` comments, which attach to the next `def`/`class` by line number. `extract_calls` resolves `self.attr.op()` via the attribute's type hint, `param.op()` via the parameter's annotation, and `Class(...)` as a create message. Everything else is recorded as `callee_type=None`.

**TypeScript adapter.** Uses `tree-sitter` + `tree-sitter-typescript` and one `queries/structure.scm` with captures for `class_declaration`, `interface_declaration`, `enum_declaration`, `public_field_definition`, `method_definition`, `extends_clause`/`implements_clause`, type annotations and `// trace:` comments. A second `calls.scm` captures `call_expression` on `this.x.y()`. That is about 150 lines of Python plus two query files.

| Extractable | Reliability |
|---|---|
| Classes, interfaces, enums (+ values), inheritance/realisation | exact |
| Attributes, operations, parameter/return types, visibility | exact *if type-annotated* (the code agent enforces annotations; mypy/tsc check) |
| Imports → package dependencies, cycles | exact |
| Associations: `x: B` → 1, `x: B \| None` → 0..1, `x: list[B]` → * | heuristic. Lower bounds (1..* vs *), aggregation/composition, role names and bidirectionality cannot be recovered |
| Calls on typed receivers / constructor calls | good; duck-typed, `getattr` and callbacks stay unresolved |
| Runtime behaviour, `alt`/`loop` semantics, state transitions, business-rule logic | **not** extractable statically |

## 2. Drift detection

**Inputs:** `design` (current model), `code` (adapter output), `baseline` (`.sync/baseline.json`, written after every approved sync: model snapshot, code `CodeStructure`, fingerprints).

**Matching code symbols to design elements** happens in four passes. Each pass only sees what earlier passes left unmatched.
1. **Trace ID:** the `# trace: CLS-03` comment matches the element ID exactly. Confidence 1.0.
2. **Qualified name:** same class name / `Class.op` / `Class.attr`. Confidence 0.95.
3. **Rename candidates:** for each unmatched pair (design element missing in code, code symbol not in design) of the same kind and the same owner class, score = 0.4·name similarity (normalised Levenshtein over snake/camel tokens) + 0.4·structural similarity (Jaccard of member names for classes; parameter-type list plus return type for operations; type for attributes) + 0.2·*same body fingerprint as baseline*. The last term is the strongest signal: a renamed method whose body is unchanged is a rename. Match greedily by descending score. A score ≥ 0.75 is a rename and ≤ 0.45 is delete+add.
4. **LLM-assisted (only 0.45–0.75):** one batched DeepSeek call with both signatures, bodies and the owning class description. It answers JSON `{pair, verdict: rename|unrelated, reason}` and the result is shown with confidence "LLM". When the budget is exhausted the pair stays "ambiguous", for the developer to decide.

Renames are therefore found by structure and baseline, not by the name alone. Pass 3 also handles a method **moved** between classes (same fingerprint, different owner) as a separate `MOVED` kind.

**Structural diff** (per matched pair, plus the leftovers). Each finding is classified three-way:

| Design vs baseline | Code vs baseline | Classification | Default repair |
|---|---|---|---|
| changed | unchanged | `DESIGN_AHEAD` | code ← design |
| unchanged | changed | `CODE_AHEAD` (manual edit) | design ← code |
| changed | changed, equal | `CONVERGED` | none, update baseline |
| changed | changed, different | `CONFLICT` | developer decides |

**Finding kinds:** `CLASS_ADDED/REMOVED/RENAMED/MOVED`, `ATTR_*` incl. `ATTR_TYPE_CHANGED`, `OP_*` incl. `OP_SIGNATURE_CHANGED`, `GENERALISATION_CHANGED`, `ASSOC_ADDED/REMOVED/MULTIPLICITY_CHANGED`, `ENUM_VALUES_CHANGED`, `SEQ_CALL_MISSING` (§6), `TRACE_COMMENT_MISSING`, `UNPARSABLE`.

**Severity:**
- **ERROR**: the code breaks the contract. A design class/public operation is missing, a signature is incompatible, a sequence message has no call, an enum differs from the state machine.
- **WARNING**: the design is incomplete or out of date. Public code element not in the design, attribute type changed, association changed.
- **INFO**: private helpers, a missing trace comment with a confident name match, body-only changes. Body-only edits are not drift but are recorded, because they protect hand edits (§3).

**Drift report (A20)** is `06-maintenance/drift-report.md`, rendered from a `DriftReport` JSON kept next to it for the UI:

```markdown
# Drift report — 2026-12-02 14:03 — baseline a41f9c (CR-02)   adapter: python (deterministic)
Summary: 4 findings (1 ERROR, 2 WARNING, 1 INFO) · 3 code-ahead · 1 design-ahead · 0 conflicts
| # | Sev | Kind | Design element | Code symbol | Side | Conf. | Proposed repair | Decision |
| 1 | WARN | ATTR_RENAMED | ATT-07 Task.title | todo/model.py:12 Task.name | code-ahead | 0.91 (body/refs) | design ← code | ✔ applied |
| 2 | WARN | OP_ADDED | — | Task.archive() :31 | code-ahead | 1.0 | add OP to CLS-01, link REQ? (LLM suggests REQ-05) | ✔ applied |
| 3 | ERROR | SEQ_CALL_MISSING | SD-02 msg 3 TaskService→TaskRepo.save | TaskService.complete :48 | code-ahead | 1.0 | code ← design | ✔ applied |
| 4 | INFO | BODY_CHANGED | OP-11 Task.is_overdue | :40 | code-ahead | — | protect from regeneration | — |
Affected after repair: views CD-1, SD-02 re-rendered · tests T-UC03-1 suspect → re-run ✔
```

Drift detection runs on demand (button / chat "check drift"), automatically before every change request, and after every code-writing step as a self-check: the generated code must be drift-free against the design it came from. That last run is cheap regression evidence for C7.

## 3. Repair in both directions

**The developer decides, always.** The system *proposes* a direction per finding (from the three-way classification) and offers grouped actions: "accept all code-ahead → update design", "accept all design-ahead → patch code", and per-finding override. Conflicts have no default.

**design ← code** (deterministic first):
1. Turn findings into **model operations** (`RenameElement`, `AddOperation`, `SetType`, `AddAssociation`, …). These are the same operation types the design agent and the PlantUML parser use (ADR 0006 path 2), so we build a single apply/undo mechanism.
2. The LLM is used only to fill semantics the code lacks: a one-line description and a suggested trace link to an existing REQ/UC, or a flag "no requirement → new requirement?". The suggestion opens the requirement side (§4).
3. Apply, then re-render **all** views. Because elements are referenced by ID, a rename in the class diagram shows up in every sequence diagram for free.
4. Run the consistency rules (§5), then impact analysis: tests and requirements linked to changed elements become *suspect*.
5. Write the trace comment into the code if it was missing, update the baseline, and record the run in A20 and RUN-LOG.

**code ← design** (partial regeneration):
1. Changed elements → the set of affected symbols (`locate`) plus their callers (from `extract_calls`), so that a rename also updates call sites.
2. Deterministic edits are made without the LLM. Renames of attributes and operations are done by token-safe rename (Python: `rope` or an `ast`-located span rewrite; TS: tree-sitter spans). New skeleton members come from `scaffold` templates.
3. Bodies that need logic go to the **code agent with a narrow context**: the target symbol's current source, the owning class's signatures, the relevant sequence diagram fragment and REQ text. Output is one symbol, applied via `replace_symbol` / `insert_member`.
4. **Protection rule:** if a target symbol's fingerprint ≠ baseline (hand-edited), the patch is shown as a three-way diff (baseline / yours / proposed). The default is *keep yours and only apply the signature change*.
5. Run the adapter's type check plus the affected tests, then re-run drift. It must be clean, or the change goes back to the developer (bounded: 2 repair attempts, NFR-06).

**Display:** the drift panel shows the findings table. Clicking a finding opens a split view with the diagram element highlighted on the left and the code span on the right (this reuses the C5 navigation). The patch preview is a unified diff per file.

## 4. Change propagation

**Trace graph** (from `trace.json`, owned by the traceability area): nodes = REQ, UC, domain class, design class/op/attr, sequence message, component, node, code symbol, test, deploy file. Edges are typed and directed downstream (`realises`, `refines`, `implements`, `verifies`, `deploys`).

**Impact analysis** (deterministic, about 40 lines):
```
suspect(changed_nodes):
  frontier = changed_nodes; result = {}
  while frontier: n = pop
    for e in out_edges(n) ∪ (in_edges(n) if n.kind in CODE|DESIGN else ∅):   # code/design edits also flag upward
      m = other(e); if m not in result:
        result[m] = Reason(via=n, edge=e.type, distance=d(n)+1)
        if e.type != "verifies": frontier.push(m)   # tests are leaves
  return result grouped by layer, sorted by distance
```
Upward edges are followed one hop only. A code change makes its design element and that element's REQ *suspect for review*, not for regeneration. Orphans (changed elements with no trace link) are reported as a finding in their own right.

**Status per element** during a CR: `changed` → `suspect` → (`regenerated` | `confirmed-unchanged` | `rejected`). The CR is complete when no suspect remains, and that is the C2 evidence: "CR-02 touched 1 REQ, 1 UC, 3 design elements, 2 views, 4 code symbols, 3 tests; 37 elements checked and left untouched".

**Order** (always downstream, one approval gate per layer, batched diff with "approve / edit / reject / approve all remaining"):
REQ → use cases + domain model → design classes → sequence/activity/state → (re-render all views, consistency rules) → code patches → tests (regenerate suspect tests, run *all*) → deployment (only if components, nodes, dependencies or ports changed: rebuild + smoke test) → `CR-nn.md` + new baseline + git commit.

| Change kind | Entry point | Upstream review | Downstream |
|---|---|---|---|
| Requirement | REQ edit | — | full order above |
| Design | model op (chat or PlantUML edit) | REQ link check (coverage) | design views → code → tests → deploy |
| Code (manual) | drift report, `CODE_AHEAD` | design ← code, REQ suspect | other code (callers), tests |

**Deterministic vs LLM:** trace traversal, structure extraction, diff, matching passes 1–3, rule checks, rendering, renames and skeleton patches, test runs and baselines are deterministic. The LLM produces requirement text, the design delta for a changed REQ (as model operations, validated against the schema), method bodies, new test bodies, rename verdicts in the ambiguous band, and REQ-link suggestions.

```mermaid
sequenceDiagram
    actor Dev as Developer
    participant O as Orchestrator (LangGraph)
    participant RA as Requirements agent
    participant CH as Change/consistency agent
    participant DA as Design agent
    participant CA as Code agent
    participant AD as LanguageAdapter
    participant TA as Test agent
    Dev->>O: "Tasks need a due date; list overdue tasks"
    O->>CH: pre-check drift(baseline, design, code)
    CH->>AD: extract_structure()
    CH-->>O: clean (or drift → resolve first)
    O->>RA: revise REQ-04 / add REQ-07
    RA-->>Dev: REQ diff  [gate 1: approve]
    O->>CH: impact(REQ-07)
    CH-->>Dev: suspect set grouped by layer (1 UC, 2 classes, 1 SD, 3 symbols, 2 tests)
    O->>DA: propose model ops for suspect design elements
    DA-->>CH: ops (JSON, schema-validated)
    CH->>CH: apply, re-render views, run rules L1–L5 + coverage
    CH-->>Dev: diagram diff + rule results  [gate 2: approve]
    O->>CA: patch only affected symbols (narrow context)
    CA->>AD: replace_symbol / insert_member
    AD-->>Dev: unified diffs, hand-edited symbols protected  [gate 3: approve]
    O->>TA: regenerate suspect tests, run all
    TA->>AD: run_tests()
    TA-->>Dev: results per REQ  [gate 4: approve]
    O->>CH: post-check drift (must be clean), write CR-03.md, new baseline, git commit
```

## 5. Consistency checks as rule functions

`def rule(model: DesignModel) -> list[Finding]`, registered in `consistency/rules.py`. They run after every model change and their results feed the design critic's A14 report.

| ID | Rule | Deterministic? |
|---|---|---|
| L1 | Business rule identical in activity guard, state transition and sequence self-message | **Yes, if** the model has a `BusinessRule` element and the three places *reference its ID* (ask the model area for this). Without that the comparison is free text and needs the LLM critic. |
| L2 | Every sequence participant is a component; every component is on a node | yes |
| L3 | Nothing contradicts a stated constraint | no, LLM critic (constraints are prose) |
| L4 | State machine states = status enum values | yes (set equality, case-normalised) |
| L5 | Every UC actor appears as lifeline/swimlane or has an explicit assumption | yes |
| COV-1..4 | FR → ≥1 UC; UC → ≥1 sequence (medium/large); design class → REQ or `«technical»`; UC → ≥1 test | yes |
| S-1..4 | No cyclic class/package dependencies; God class (> 12 ops or > 3 associations as heuristic); every op in a sequence message exists on the receiver class; every association end type exists | yes |
| D-1 | Information Expert / Creator placement, unclear responsibilities | LLM critic |

The LLM critic is used only for L3, D-1, notation semantics (is "Manage stuff" verb + object?) and to *explain* deterministic findings and propose fixes as model ops.

## 6. Behavioural conformance

- **Level 1 (must, static):** for each sequence message `A → B.op()` that is inside the activation of `A.caller_op`, check that `extract_calls(caller_op)` contains a call resolved to `B.op`. Report `SEQ_CALL_MISSING` (ERROR) or `SEQ_CALL_UNRESOLVED` (INFO, when the receiver is not typed). Also check the **relative order** of the first call occurrences against message order (WARNING). `alt`/`loop` fragments are not checked, except that calls inside an `alt` may be absent on one branch, so they downgrade to WARNING.
- **Level 2 (could, Python only, about 80 lines):** `runtime_trace` runs the sequence-scenario tests under `sys.setprofile`, keeps only calls between design classes, and compares the observed call sequence with the diagram's message sequence (longest-common-subsequence score per diagram). This would make a strong slide ("SD-02 conforms 100% statically, 5/5 messages observed at runtime"), but we build it only if Level 1 and the demo are done by 30 Nov.
- Activity and state diagrams: only L4 (enum) and the test agent's scenario tests. No static checking.

## 7. C2 demo (about 2 min, small or medium showcase, pre-approved up to P6)

1. **Requirement change (45 s):** "Tasks get a due date; I want to list overdue tasks." Show the impact panel: *1 REQ new, 1 UC extended, 2 design elements, 1 sequence, 3 code symbols, 2 tests suspect; deployment unaffected*. Approve all remaining, then the views re-render with the change highlighted. The code diff touches only `Task` and `TaskService.list_overdue`, and the badge reads **"patched 18 of 410 lines, 0 hand edits overwritten"**. New tests are green.
2. **Design change (30 s):** in the PlantUML pane rename `complete()` to `mark_done()` and add enum `Priority`. Both class diagram and sequence diagram update (same ID), callers are renamed deterministically with no LLM call, and tests are green.
3. **Manual code edit (45 s):** in the editor, beforehand, rename `title` → `name`, add `archive()`, and delete the `repo.save()` call. Click "Check drift" for **3 findings: 1 rename (not delete+add, confidence 0.91), 1 added op, 1 missing sequence call (ERROR)**. Choose design ← code for the first two and code ← design for the third. The badge reads **"3 findings · 2 design updated · 1 code repaired · drift clean · tests 12/12"**.

**Evidence for the report:** a **drift benchmark**, a script that applies about 30 seeded edits to a showcase (renames, adds, deletes, signature changes, moved methods, combined rename+signature change, removed calls, dynamic `setattr`). For each run it records *detected / correctly classified / correct direction*, deterministic vs LLM fallback (ENV-65, ADR 0003 consequence). Also: per CR, the elements changed vs checked-unchanged, lines patched / total LOC, hand edits preserved, LLM calls and cost.

## 8. Where it fails (for the report), risks, scope cuts

- **Behavioural drift** is not detected. A changed method body that alters business logic passes the structural check; only tests catch it, and only if the oracle came from requirements.
- **Dynamic Python:** `getattr`, monkey-patching, attributes created outside `__init__`, decorators that generate methods, and untyped receivers. These show up as unresolved or missing.
- **Rename and change at once** (new name + new signature + new body) is classified as delete+add. Class splits and merges are reported as several unrelated findings.
- **Associations:** multiplicity lower bounds, composition vs aggregation and bidirectionality are design-only. Code ← design for these is advisory.
- **The developer deletes trace comments:** matching degrades to names and heuristics, and confidence drops. This is visible in the report.
- **LLM patches** can still break neighbouring code. This is mitigated by narrow context, type check, tests and two attempts, then hand-back.
- **Requirement-level semantic conflicts** (a new REQ contradicts an old one) are left to the LLM critic, best effort.
- **Risks:** the dependency on the model and trace formats from other areas (agree on them this week), the budget during the demo (cache the LLM steps of the demo CR, say so), and the TS adapter eating time.
- **Scope order** (cut from the bottom): Python adapter + structural diff + matching passes 1–3 + three-way baseline + impact traversal + symbol patching + rules L2/L4/L5/COV + Level 1 calls (**must, by 26 Nov**) → drift benchmark + LLM matching pass 4 (**should**) → TS adapter `extract_structure` + `run_tests` only (**should, large showcase**) → runtime conformance, MOVED detection, TS patching (**could**).

## Assumptions about other areas

- **Artefact model:** Pydantic types `ClassDef`, `Attribute`, `Operation`, `Parameter`, `Association`, `EnumDef`, `Message`, `BusinessRule` with stable IDs. Types are usable *without* IDs, because the adapter fills them from code. There is one shared `ModelOp` type for edits, with apply and undo.
- **Traceability:** `trace.json` has typed, directed edges, including `implements` (design → code qualname) and `verifies` (test → REQ/UC/SD). The test agent tags tests (`@pytest.mark.trace("UC-03")` / comment) so `run_tests` can report per requirement.
- **Orchestration:** LangGraph `interrupt` gates can present a batched diff and resume with approve/edit/reject per item. The change agent can call the design, code and test agents as subroutines.
- **Testing/deployment:** the deploy agent records which components map to which deploy files, so the propagation step can decide whether to rebuild.
- **Storage:** each showcase is a git repo, with one commit per approved gate. That gives rollback and before/after evidence, and the baseline hash is the commit hash.
- **UX/demo:** the UI has a drift panel, a split diagram/code view with element highlighting, and a unified-diff preview. The demo showcase is the small/medium one with a pre-approved P1–P6 state.
