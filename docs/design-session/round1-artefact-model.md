# Round 1 — Artefact Model & Traceability (proposal)

> Role: artefact model & traceability architect · Date: 2026-11-09 · Status: **proposal, not decided**
> Builds on ADR 0003 (adapters), 0004 (DeepSeek budget), 0005 (LangGraph), **0006 (model = truth)**.
> Answers Q6 (artefact store + trace format). Numbers A1–A22 refer to the [artefact catalogue](../artefact-catalogue.md).

## 0. The core idea in three sentences

Every element of every view exists **exactly once** in one Pydantic `ProjectModel`, with a stable ID assigned
by code (never the LLM). Diagrams, `requirements.md`, code skeletons and test stubs are **projections** of that
model; cross-view references are IDs, so a rename is one field write and all views re-render (P3 by
construction). LLM agents never write files — they emit small, typed **patch operations** that are validated,
shown as a diff, approved, applied and committed.

## 1. The Pydantic model (`src/env/artefacts/model.py`)

```python
ID = Annotated[str, StringConstraints(pattern=r"^[A-Z]{2,4}-\d{3}(\.\d+)?$")]

class Status(StrEnum): DRAFT="draft"; PROPOSED="proposed"; APPROVED="approved"; DEPRECATED="deprecated"

class Element(BaseModel):                 # base of everything with an ID
    id: ID
    name: str
    description: str = ""
    status: Status = Status.DRAFT
    origin: Literal["llm", "developer", "adapter"] = "llm"
    rationale_ref: ID | None = None       # -> DesignDecision ("why?")
    model_config = ConfigDict(extra="forbid")   # LLM can't smuggle fields in

# ---------- P1: requirements (A2, A3, A4)
class AcceptanceCriterion(BaseModel):
    id: ID                                 # AC-001.1 (sub-ID of the requirement)
    given: str; when: str; then: str       # Gherkin-ish -> test oracle (P5)

class Requirement(Element):                # REQ-001 (FR) / NFR-001
    kind: Literal["functional", "non_functional"]
    priority: Literal["must", "should", "could"] = "must"
    nfr_category: Literal["performance","security","usability","reliability","constraint"] | None = None
    acceptance: list[AcceptanceCriterion] = []
    source_clarifications: list[ID] = []   # CLQ-…
    flags: list[Literal["ambiguous", "untestable", "conflict"]] = []   # ENV-13

class Clarification(Element):              # CLQ-001
    question: str; answer: str | None = None
    options: list[str] = []                # multiple-choice speeds up the demo
    assumption_if_unanswered: str | None = None

class GlossaryTerm(Element):               # TRM-001; maps 1:1 to DomainConcept when it becomes one
    synonyms: list[str] = []

class BusinessRule(Element):               # BR-001 — first-class! (Lakeside rule 1)
    condition: str                         # canonical text, e.g. "covered and minor and amount < 2000 and confidence >= 0.9"

class Constraint(Element):                 # CON-001 (Lakeside rule 3)
    text: str
    forbids: list[tuple[ID, ID]] = []      # optional machine-checkable form: no message/link between these

# ---------- +1 Scenarios (A5)
class Actor(Element): kind: Literal["human", "system", "time"] = "human"          # ACT-001
class FlowStep(BaseModel):
    n: str; actor_ref: ID | None; text: str; rule_ref: ID | None = None
class UseCase(Element):                    # UC-001 ("verb + object")
    primary_actor: ID; secondary_actors: list[ID] = []
    pre: str = ""; post: str = ""
    main_flow: list[FlowStep] = []; alt_flows: dict[str, list[FlowStep]] = {}
    includes: list[ID] = []; extends: list[ID] = []

# ---------- Logical view (A6, A7, A10)
class DomainConcept(Element):              # DOM-001 — analysis level, no types/methods
    attributes: list[str] = []
class DomainAssociation(Element):          # DAS-001
    source: ID; target: ID; label: str; mult_source: str; mult_target: str

class TypeRef(BaseModel):                  # either a primitive or a reference to a model type
    name: str; ref: ID | None = None; collection: Literal[None, "list", "set", "optional"] = None
class Attribute(BaseModel):
    id: ID; name: str; type: TypeRef; visibility: Literal["+","-","#","~"] = "-"; static: bool = False
class Parameter(BaseModel): name: str; type: TypeRef
class Operation(BaseModel):                # OP-… (global IDs, so sequences can reference them)
    id: ID; name: str; params: list[Parameter] = []; returns: TypeRef | None = None
    visibility: Literal["+","-","#","~"] = "+"; abstract: bool = False; static: bool = False
    rule_refs: list[ID] = []               # BR-… implemented here (self-message in sequence)
class DesignClass(Element):                # CLS-001
    stereotype: Literal["entity","service","controller","repository","interface","abstract","dto"] | None = None
    realises_concept: ID | None = None     # DOM-…  (analysis -> design refinement)
    attributes: list[Attribute] = []; operations: list[Operation] = []
    generalises: list[ID] = []; implements: list[ID] = []
    component: ID | None = None            # CMP-… (development view placement)
    technical: bool = False                # no REQ needed if true (critic rule)
class Association(Element):               # ASC-001
    kind: Literal["association","aggregation","composition","dependency"]
    source: ID; target: ID; label: str; role_target: str | None = None
    mult_source: str = "1"; mult_target: str = "*"; navigable: Literal["->","<-","<->"] = "->"
class Enumeration(Element):               # ENM-001
    literals: list[str]
class State(BaseModel): id: ID; name: str; literal: str | None = None   # literal of the status enum
class Transition(BaseModel):
    id: ID; source: ID; target: ID; trigger: str = ""; guard_rule: ID | None = None; effect_op: ID | None = None
class StateMachine(Element):              # SM-001
    context_class: ID; status_enum: ID; states: list[State]; transitions: list[Transition]
    initial: ID; finals: list[ID]

# ---------- Process view (A8, A9)
class Participant(BaseModel):
    id: ID; ref: ID                        # ACT-, CLS-, or CMP- — never a free-text name
class Message(BaseModel):
    id: ID; source: ID; target: ID         # participant IDs
    op_ref: ID | None = None               # OP-…  (None only for actor stimuli / returns)
    kind: Literal["sync","async","return","create","self"] = "sync"
    args: str = ""; rule_ref: ID | None = None
class Fragment(BaseModel):
    kind: Literal["alt","opt","loop"]; branches: list[tuple[str, list["SeqItem"]]]  # (guard, items)
SeqItem = Message | Fragment
class SequenceDiagram(Element):           # SEQ-001
    use_case: ID; scenario: Literal["main"] | str = "main"
    participants: list[Participant]; items: list[SeqItem]
class ActivityNode(BaseModel):
    id: ID; kind: Literal["start","action","decision","merge","fork","join","end"]
    label: str = ""; lane: ID | None = None   # ACT- or CMP-
class ActivityEdge(BaseModel):
    source: ID; target: ID; guard: str | None = None; guard_rule: ID | None = None
class Activity(Element):                  # ACTV-001
    use_cases: list[ID]; nodes: list[ActivityNode]; edges: list[ActivityEdge]

# ---------- Development + physical views (A11, A12)
class Interface(Element):                 # IFC-001
    operations: list[ID]                  # OP-… owned by an interface DesignClass
class Component(Element):                 # CMP-001
    provides: list[ID] = []; requires: list[ID] = []; external: bool = False
    language: str = "python"              # picks the adapter (ADR 0003)
class Node(Element):                      # NOD-001
    kind: Literal["device","execution_env","container"]; parent: ID | None = None
class DeployArtifact(Element):            # ART-001 e.g. "api image"
    node: ID; manifests: list[ID]          # CMP-…
class CommPath(Element):                  # CPA-001
    a: ID; b: ID; protocol: str            # "HTTPS/JSON", "SQL"

# ---------- Cross-cutting
class DesignDecision(Element):            # DEC-001 (A13)
    context: str; options: list[str]; choice: str; consequences: str; affects: list[ID]
class TestCase(Element):                  # TST-001 (A16)
    level: Literal["unit","integration","scenario","smoke"]
    verifies: list[ID]                    # REQ / AC / UC / SEQ
    arrange: str; act: str; expected: str  # oracle text comes from AC, not from code
    code_symbol: str | None = None         # SYM-… once generated
    last_result: Literal["pass","fail","error","not_run"] = "not_run"
class ChangeRequest(Element):             # CR-001 (A19)
    kind: Literal["requirement","design","code","bug"]
    text: str; impact: list[ID] = []; patch_ids: list[str] = []; commit: str | None = None

class ProjectModel(BaseModel):            # one file per showcase: model/model.json
    schema_version: int = 1
    meta: dict
    requirements: dict[ID, Requirement]; clarifications: dict[ID, Clarification]
    glossary: dict[ID, GlossaryTerm]; rules: dict[ID, BusinessRule]; constraints: dict[ID, Constraint]
    actors: dict[ID, Actor]; use_cases: dict[ID, UseCase]
    concepts: dict[ID, DomainConcept]; domain_assocs: dict[ID, DomainAssociation]
    classes: dict[ID, DesignClass]; associations: dict[ID, Association]; enums: dict[ID, Enumeration]
    state_machines: dict[ID, StateMachine]; sequences: dict[ID, SequenceDiagram]; activities: dict[ID, Activity]
    interfaces: dict[ID, Interface]; components: dict[ID, Component]
    nodes: dict[ID, Node]; artifacts: dict[ID, DeployArtifact]; comm_paths: dict[ID, CommPath]
    decisions: dict[ID, DesignDecision]; tests: dict[ID, TestCase]; changes: dict[ID, ChangeRequest]
    traces: list["TraceLink"]
```

**Why cross-view IDs make P3 automatic.** A sequence message stores `op_ref="OP-014"`, not the string
`"checkAvailability()"`. Renaming `OP-014` to `isAvailable` changes one field; the class renderer and the
sequence renderer both read the name from `OP-014`, so both diagrams change in the same render pass. The same
holds for actors in use cases/swimlanes/lifelines, status literals in enum/state machine, and business rules in
activity guards/state guards/self-messages (`BusinessRule` is first-class precisely so Lakeside rule 1 becomes
*"all three places point to BR-003"* instead of string comparison). What IDs **cannot** make automatic is
*semantic* propagation (e.g. "a booking now needs a deposit" → new attribute + new message + new test) —
that remains the change agent's job (§6, other area).

## 2. ID scheme and how the LLM changes the model

**Format** `PREFIX-NNN`: REQ, NFR, AC (`AC-001.2`), CLQ, TRM, BR, CON, ACT, UC, DOM, DAS, CLS, ASC, ENM, ATT,
OP, SM, STA, TRN, SEQ, PAR, MSG, ACTV, AN, CMP, IFC, NOD, ART, CPA, DEC, TST, CR, SYM. Prefixes are
human-readable in demos ("REQ-004 → UC-002 → CLS-003 → `BookingService.book` → TST-007").

**Code assigns IDs, never the LLM.** IDs are per-prefix counters in `model.json.meta.counters`, never reused
(deleted IDs become tombstones with status `deprecated` so old commits, comments and CR files stay resolvable).

**Patch operations, not regeneration** (recommended). Full regeneration is unstable (the LLM renames, reorders,
re-IDs), expensive on a daily budget, and destroys clean diffs. Instead agents output a `ModelPatch`:

```python
class Op(BaseModel):
    op: Literal["add", "update", "remove", "rename", "link", "unlink", "move"]
    target: ID | str          # existing ID, or a temp handle "$new1" for an add
    collection: str | None    # for add: "classes", "use_cases", …
    fields: dict = {}         # partial fields for add/update
    reason: str               # shown in the diff UI, feeds RUN-LOG
class ModelPatch(BaseModel):
    agent: str; phase: str; ops: list[Op]; summary: str
```

Within one patch the LLM refers to new elements via temp handles (`$c1`, `$op1`); `apply_patch()` allocates
real IDs, rewrites all handle references, then validates (§6). On validation failure, the error list goes back
to the agent (max 2 retries, NFR-06), then to the developer. The LLM receives a **compact model view**
(`ID name: key fields`, ~1 line per element) plus the full JSON only of the elements in scope — this keeps
prompts small. Exception: the very first P2 generation of an empty design may emit a big `add`-only patch —
same format, so no second code path.

Benefits: cheaper (DeepSeek outputs a few ops instead of the whole model), deterministic replay, the approval UI
is literally a patch viewer, and every change is attributable (agent, reason) — strong C2 evidence.

## 3. Trace model

```python
class LinkType(StrEnum):
    DERIVES = "derives"       # CLQ -> REQ, REQ -> REQ (refined)
    REALISES = "realises"     # UC/SEQ/ACTV/CLS/CMP -> REQ
    REFINES = "refines"       # CLS -> DOM, SEQ -> UC, ACTV -> UC, OP -> UC step
    IMPLEMENTS = "implements" # SYM -> CLS/OP/ATT/CMP
    VERIFIES = "verifies"     # TST -> REQ/AC/UC/SEQ ; SYM(test fn) -> TST
    DEPLOYS = "deploys"       # ART -> CMP, file in 05-deploy -> ART/NOD
    JUSTIFIES = "justifies"   # DEC -> any
    CHANGES = "changes"       # CR -> any element touched
class TraceLink(BaseModel):
    source: ID; target: ID; type: LinkType
    origin: Literal["structural", "llm", "developer", "adapter"]; confidence: float = 1.0
```

**Where stored.** Two kinds:
1. *Structural* links are implied by fields (`sequence.use_case`, `class.realises_concept`, `message.op_ref`,
   `test.verifies`). They are **derived** on load, never stored twice → can't go stale.
2. *Free* links (CLS-003 realises REQ-004) are stored in `ProjectModel.traces`.

`trace.json` (A21) is an **export** written on every commit: the union of both, plus code-symbol links. It is
a generated file for graders/tools, not a second source of truth (avoids two-writer conflicts).

**Code symbols.** Adapters (ADR 0003) return `CodeSymbol(id="SYM-…", kind, qualname, file, line_start,
line_end, language, trace_ids: list[ID])`. SYM IDs are content-free hashes of `language:qualname`
(`SYM-py:booking.service.BookingService.book`) so they are stable across re-extraction. The link
`SYM → OP-014` comes from two independent sources:
- the generated `# trace: OP-014 REQ-004` comment directly above the def (or docstring line `Trace: …`), parsed by the adapter;
- a **name match** against the model (class name + operation name), used as fallback and for drift detection.
Agreement of both = confidence 1.0; comment only = 0.9 (renamed in code → drift!); name only = 0.7 (developer
wrote new code). Comments carry only the most specific ID (OP/CLS/TST); the REQ is reached via the graph, so a
requirement re-mapping does not require editing code. Code-map (A15) = `03-code/.code-map.json`, regenerated by
the adapter after every P4 / manual edit.

**Navigation both ways (C5).** One `TraceGraph` (networkx `MultiDiGraph`) built from model + code-map:
`trace_up(id)` (code → OP → CLS → REQ) and `trace_down(id)` (REQ → UC → SEQ → OP → SYM → TST). The UI calls
`GET /trace/{id}` and shows a breadcrumb chain; clicking a diagram element (IDs are in the SVG, §5) or a code
line (line → SYM via code-map) opens the same panel. Line → symbol lookup is a range lookup over the code-map.

**Coverage / matrix** (computed, not stored): for each REQ (must/should): `realised` (≥1 UC/CLS), `designed`
(≥1 SEQ or OP reachable), `implemented` (≥1 SYM reachable), `verified` (≥1 TST), `passing` (all those TSTs pass).
Rendered as `traceability-matrix.md` + a UI table with red cells — the matrix directly answers C5 and is a
P3 self-review input ("uncovered requirements").

## 4. Storage, versioning, approval

```
showcases/<name>/                 # its own git repo (git init by the environment)
  model/model.json                # THE source of truth (sorted keys, 2-space indent → readable diffs)
  model/patches/0001-P1-requirements.json …   # every applied ModelPatch, append-only
  00-input/description.md                     # A1 (immutable)
  01-requirements/requirements.md             # A3 rendered (editable, see below)
  01-requirements/clarifications.md glossary.md            # A2, A4 rendered
  02-design/use-cases.puml|.svg  use-cases.md             # A5 (+ UC descriptions)
  02-design/domain-model.puml  design-classes.puml        # A6, A7
  02-design/sequences/SEQ-001.puml  activities/ACTV-001.puml  states/SM-001.puml   # A8–A10
  02-design/components.puml  deployment.puml              # A11, A12
  02-design/decisions.md  review.md                       # A13, A14
  03-code/…  03-code/.code-map.json                       # A15
  04-tests/test-plan.md  tests/…  test-report.md          # A16, A17
  05-deploy/Dockerfile compose.yaml run.sh smoke.md       # A18
  06-maintenance/CR-001.md  drift-report.md               # A19, A20
  trace.json  traceability-matrix.md  RUN-LOG.md          # A21, A22
```

Rendered files (`.puml`, `.svg`, `.md`) are committed too, so GitHub shows readable history without running
the tool. **One commit per approved step**: `P2: approve design (patch 0004, 37 ops) [UC-001..UC-004]`,
`CR-002: add deposit to booking (12 ops, 3 files, 2 tests)`. Commit trailers list touched IDs →
`git log --grep CLS-003` is element history for free. The commit hash is stored on the CR. The LangGraph
checkpointer handles in-flight state; git handles approved state — clean separation.

**Approval status** lives per element (`Element.status`) plus per view in `meta.approvals[view] =
{status, commit, approved_at}`. A patch touching an approved element flips it (and every element tracing
down from it) to `proposed` → the UI shows "3 approved elements need re-approval" — impact analysis made
visible.

**Manual edits to `requirements.md`.** The markdown is rendered with one block per requirement, headed
`### REQ-004 · Must · <name>` and AC bullets `- AC-004.1 Given … when … then …`. On save we diff
against the last rendered version:
1. deterministic parse of the block structure (heading regex + bullets) → `update` / `add` / `remove` ops;
   a block without an ID → `add` (new REQ ID assigned);
2. if the structure is broken, the requirements agent translates the text diff into ops (LLM fallback, same
   as PlantUML path 3);
3. the resulting patch is shown for confirmation → applied → re-rendered (normalising formatting).
Same mechanism for `glossary.md` and `use-cases.md` descriptions. Hand-editing `model.json` is allowed but
validated before load.

## 5. PlantUML

**Renderers** (`src/env/render/`, pure functions `model → str`, Jinja-free f-strings + one style header):
`use_case`, `domain_model`, `design_class`, `sequence` (per SEQ), `activity` (per ACTV), `state` (per SM),
`component`, `deployment` = 8, plus `trace_view` (optional: one REQ's slice as a small class-like graph — very
nice for the C5 demo).

**Canonical style rules.** Fixed `!include style.iuml` (skinparam, monochrome + one highlight colour,
`hide empty members` in domain model, `left to right direction` for use cases); elements sorted by ID;
aliases = IDs (`class "Booking" as CLS_003`); one statement per line; multiplicities always quoted;
no free layout hints except those the renderer emits. Highlighting: elements with status `proposed` or
listed in a drift report get `#line:orange` → the developer sees what changed.

**Embedding IDs.** Primary: the **alias is the ID** (`participant "BookingService" as CLS_003`,
`usecase "Book room" as UC_001`). Operations/attributes/messages can't have aliases, so the renderer
appends a trailing comment line `' @id OP-014` after the member/message line (PlantUML ignores `'`
comments; the parser reads them). Optional visible `<<REQ-004>>` stereotypes are toggled off by default
(clutter). For clickable SVGs we emit `[[#CLS-003]]` links, so the UI maps SVG clicks to IDs.

**Canonical parser scope** (`src/env/render/parse/`, hand-written line parser, no grammar library):
class diagrams (class/enum/interface, attributes `vis name: Type`, operations `vis name(p: T): R`,
association lines with labels/multiplicities, generalisation), use case (actor, usecase, association,
include/extend, rectangle boundary), sequence (participant/actor, `->`/`-->` messages, `alt/else/loop/opt/end`).
Algorithm: parse → intermediate list → match to model by alias/`@id` → anything without an ID is `add`,
missing IDs are `remove`, changed text is `update`/`rename` → `ModelPatch` → confirm. Unknown lines →
collected and handed to the LLM translator with the patch so far. State/activity/component/deployment: LLM
path only (scope cut).

**Rendering pipeline.** Local `plantuml.jar` (pinned version, Java in the dev container, `-tsvg -pipe`,
called via `subprocess` with a 10 s timeout) as **primary** — no network dependency during the demo. Render
cache keyed by SHA-256 of the `.puml` text. Kroki/PlantUML-server docker container as optional alternative
behind the same `Renderer` interface. Since SVGs are committed, the demo can always fall back to the last
rendered SVG if Java fails.

## 6. Validation layer (`src/env/consistency/`)

Run after every patch, in this order; results are `Finding(rule, severity, element_ids, message, fix_hint)`.

1. **Schema** — Pydantic (types, enums, `extra=forbid`, ID format).
2. **Referential integrity** — every `ID` field resolves to an element of the allowed kind
   (`op_ref` → Operation, `participant.ref` ∈ {ACT, CLS, CMP}); no dangling, no cycles in generalisation.
   Errors block the patch.
3. **Deterministic rules** (Python, one function each, each tagged with source):

| Function | Rule |
|---|---|
| `lr1_business_rule_identical` | every BR referenced from ≥1 activity guard, state guard *and* sequence self-message where it applies; guards with free text that string-match a BR's condition but lack `rule_ref` → warning |
| `lr2_participants_are_components` | each SEQ participant's class has a `component`; each CMP is manifested by an ART on a NOD |
| `lr3_constraints_respected` | `Constraint.forbids` pairs never connected by message, CommPath or `requires` |
| `lr4_states_equal_enum` | `{state.literal}` == `enum.literals` of `sm.status_enum` |
| `lr5_actors_in_dynamics` | each UC actor appears as lane, lifeline, or has a DEC with `affects` = actor |
| `cov_req_realised`, `cov_uc_has_sequence`, `cov_class_traced`, `cov_req_verified` | coverage (catalogue rules) |
| `seq_messages_match_ops` | sync messages have `op_ref`, op belongs to target's class (P4: "interactions visible as calls") |
| `notation_*` | singular class names, UC "verb object" (cheap heuristic), labelled associations, decision branches labelled, every activity path reaches an end, SM has initial+final |
| `design_no_cycles`, `design_god_class` (> N ops / > M assocs) | SE summary smells |
| `drift_code_vs_design` | adapter structure vs CLS/OP/ATT (owned by consistency area, same Finding type) |

4. **LLM critic** (design critic agent) — only what code can't judge: whether a constraint's *text* is
   contradicted (rule 3 when `forbids` is empty), whether responsibilities follow Information Expert/SRP,
   ambiguity/testability of REQs (ENV-13), whether the UC set actually covers the description, whether an
   `alt` fragment covers the unhappy path described in an AC. The critic receives the deterministic
   findings so it doesn't repeat them, and it outputs `ModelPatch` proposals for fixes.

## 7. What makes this stand out (and the evidence it creates)

- **Consistency by construction + verified by rules**: rename once → 8 views change; Lakeside rules run as
  tests in < 100 ms with zero tokens. *C2/C7 evidence:* `review.md` with rule results before/after refinement.
- **Every change is a typed, attributable patch** in git: the CR-file shows exact ops, affected IDs, commit.
  *C2 evidence:* "requirement change → patch of 9 ops across REQ/UC/SEQ/CLS → 2 code files → 1 new test".
- **Bidirectional trace with dual evidence** (comment + name match) and a live coverage matrix. *C5
  evidence:* click REQ-004 → diagram highlight → code line → test, and back from a code line.
- **Drift = model diff**: adapters emit the same types, so "code says X, design says Y" is a structural diff
  with element IDs, not an LLM opinion. *C2* — report comparison deterministic vs LLM fallback (ADR 0003).
- **Budget-friendly**: patches + compact views ≈ an order of magnitude fewer output tokens than full regeneration.

## 8. Risks and scope cuts

| Risk | Mitigation / cut |
|---|---|
| DeepSeek produces invalid patches (wrong handles, wrong collections) | JSON mode + few-shot patch examples per agent; validator errors fed back (2 retries); tolerant coercion of obvious mistakes (e.g. name instead of ID if unique) |
| Model too large for 4 weeks | **Must**: REQ/AC/CLQ, Actor, UC, DOM, CLS/ATT/OP/ASC/ENM, SEQ, CMP, NOD/ART, TST, CR, BR. **Should**: SM, Activity, DEC, CON.forbids. **Cut**: CommPath detail, Interface as separate element (use `stereotype=interface`) if tight |
| Round-trip parser eats time | Class diagram parser first (needed for the design-edit demo), sequence second, use case third; everything else LLM-translated |
| Sequence fragments nesting complexity | max depth 2; renderer and parser support `alt/opt/loop` only |
| Trace comments removed by developer | name-match fallback + drift finding "lost trace" (good demo material, not a failure) |
| `model.json` merge conflicts between Torsten/Valeria in showcases | showcases are generated by the tool; humans don't edit `model.json` directly |
| Schema changes mid-project break old showcases | `schema_version` + tiny migration functions; freeze schema by ~25 Nov |

## Assumptions about other areas

- **Orchestration & agents:** every agent's output schema is `ModelPatch` (plus free-text explanation);
  only the orchestrator calls `apply_patch()` and `git commit`, after the approval `interrupt`. Agents get
  read access to the model via a `model_view(scope_ids)` tool (least privilege: e.g. test agent may only add
  to `tests`, enforced by allowed collections per agent).
- **Consistency / drift / change propagation:** impact analysis = `trace_down` + `trace_up` over the
  `TraceGraph`; drift uses adapter `CodeSymbol`s and the same `Finding` type; propagation produces one
  `ModelPatch` + code edits linked from a `ChangeRequest`. Repair "design from code" is just a patch with
  `origin="adapter"`.
- **Testing & deployment:** test generation reads `AcceptanceCriterion` (oracle) and SEQ (scenarios);
  test functions carry `# trace: TST-007`, and the test runner result (adapter `run_tests()`) updates
  `TestCase.last_result`. Deploy agent reads NOD/ART/CPA and writes files that it links via `deploys`.
- **UX / demo:** UI shows (a) patch diff with approve/reject per op, (b) SVG with clickable IDs, (c) trace
  breadcrumb panel, (d) coverage matrix. Showcase runs can be replayed from `model/patches/` without LLM
  calls (demo fallback, NFR-07).
- **Code generation (P4)** — whoever owns it: generated code must emit `# trace:` comments for CLS/OP; if we
  delegate to Codex CLI, a post-processing step re-inserts missing trace comments by name match.
