"""The project model (schema v0) — one `model/model.json` per project, everything else is generated.

Organised along the 4+1 views (docs/artefact-catalogue.md). Cross-view references are IDs, never names:
a sequence message points at `OP-014`, so renaming the operation updates class and sequence diagrams in
one render pass (P3 consistency for free). `extra="forbid"` everywhere: the LLM cannot smuggle in fields.

Schema v0 (2026-11-12); freeze v1 on 2026-11-20, after that only optional fields + `schema_version` bump.
"""

# implements: ENV-06, ENV-24, NFR-05

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

SCHEMA_VERSION = 0

Status = Literal["draft", "approved", "suspect"]
Provenance = Literal["LIVE", "REPLAY", "EDITED"]
Visibility = Literal["+", "-", "#", "~"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Element(Strict):
    """Base of every top-level element: ID, name, lifecycle status and where its content came from."""

    id: str
    name: str
    description: str = ""
    status: Status = "draft"
    provenance: Provenance | None = None
    rationale_ref: str | None = None  # DEC-… answering "why?"


# ---------- P1: requirements (A2–A4)
class AcceptanceCriterion(Strict):  # AC-
    id: str
    given: str
    when: str
    then: str


class Requirement(Element):  # REQ-
    kind: Literal["functional", "non_functional"]
    priority: Literal["must", "should", "could"] = "must"
    nfr_category: Literal["performance", "security", "usability", "reliability", "constraint"] | None = None
    acceptance: list[AcceptanceCriterion] = []
    source_clarifications: list[str] = []  # CLR-…
    flags: list[Literal["ambiguous", "untestable", "conflict", "adapted"]] = []  # ENV-13; adapted = platform equivalent


class Clarification(Element):  # CLR-
    question: str
    answer: str | None = None
    options: list[str] = []
    assumption_if_unanswered: str | None = None


class GlossaryTerm(Element):  # TRM-
    synonyms: list[str] = []


class BusinessRule(Element):  # BR- — first-class so guards, transitions and self-messages share one ID
    condition: str


# ---------- +1 scenarios (A5)
class Actor(Element):  # ACT-
    kind: Literal["human", "system", "time"] = "human"


class FlowStep(Strict):
    n: str
    text: str
    actor_ref: str | None = None
    rule_ref: str | None = None


class UseCase(Element):  # UC-
    primary_actor: str
    secondary_actors: list[str] = []
    pre: str = ""
    post: str = ""
    main_flow: list[FlowStep] = []
    alt_flows: dict[str, list[FlowStep]] = {}
    includes: list[str] = []
    extends: list[str] = []


# ---------- logical view (A6, A7, A10)
class DomainConcept(Element):  # DOM-
    attributes: list[str] = []


class DomainAssociation(Element):  # DAS-
    source: str
    target: str
    label: str = ""
    mult_source: str = "1"
    mult_target: str = "*"


class TypeRef(Strict):
    name: str
    ref: str | None = None  # CLS-/ENM- when the type is a model type
    collection: Literal["list", "set", "optional"] | None = None


class Attribute(Strict):  # ATT-
    id: str
    name: str
    type: TypeRef
    visibility: Visibility = "-"
    static: bool = False


class Parameter(Strict):
    name: str
    type: TypeRef


class Operation(Strict):  # OP- (global, so sequence messages can reference them)
    id: str
    name: str
    params: list[Parameter] = []
    returns: TypeRef | None = None
    visibility: Visibility = "+"
    abstract: bool = False
    static: bool = False
    rule_refs: list[str] = []  # BR-…
    route: str | None = None  # "GET /api/rooms": the HTTP route of a web controller's operation (ADR 0032)


class DesignClass(Element):  # CLS-
    stereotype: Literal["entity", "service", "controller", "repository", "interface", "abstract", "dto"] | None = None
    realises_concept: str | None = None  # DOM-…
    attributes: list[Attribute] = []
    operations: list[Operation] = []
    generalises: list[str] = []
    implements: list[str] = []
    component: str | None = None  # CMP-…
    technical: bool = False  # no requirement needed (critic rule)


class Association(Element):  # ASC-
    kind: Literal["association", "aggregation", "composition", "dependency"] = "association"
    source: str
    target: str
    label: str = ""
    role_target: str | None = None
    mult_source: str = "1"
    mult_target: str = "*"


class Enumeration(Element):  # ENM-
    literals: list[str]


class State(Strict):  # STA-
    id: str
    name: str
    literal: str | None = None  # literal of the status enumeration


class Transition(Strict):  # TRN-
    id: str
    source: str
    target: str
    trigger: str = ""
    guard_rule: str | None = None  # BR-…
    effect_op: str | None = None  # OP-…


class StateMachine(Element):  # SM-
    context_class: str
    status_enum: str | None = None
    states: list[State]
    transitions: list[Transition] = []
    initial: str
    finals: list[str] = []


# ---------- process view (A8, A9)
class Participant(Strict):  # PAR-
    id: str
    ref: str  # ACT-, CLS- or CMP-, never a free-text name


class Message(Strict):  # MSG-
    id: str
    source: str  # PAR-…
    target: str  # PAR-…
    op_ref: str | None = None  # OP-… (None only for actor stimuli and returns)
    kind: Literal["sync", "async", "return", "create", "self"] = "sync"
    args: str = ""
    rule_ref: str | None = None
    alt_group: str | None = None  # messages sharing a group form one `alt` fragment
    alt_guard: str | None = None


class SequenceDiagram(Element):  # SEQ-
    use_case: str
    scenario: str = "main"
    participants: list[Participant]
    messages: list[Message] = []


class ActivityNode(Strict):  # AN-
    id: str
    kind: Literal["start", "action", "decision", "merge", "fork", "join", "end"]
    label: str = ""
    lane: str | None = None


class ActivityEdge(Strict):
    source: str
    target: str
    guard: str | None = None
    guard_rule: str | None = None


class Activity(Element):  # ACTV-
    use_cases: list[str] = []
    nodes: list[ActivityNode]
    edges: list[ActivityEdge] = []


# ---------- development + physical views (A11, A12)
class Component(Element):  # CMP-
    provides: list[str] = []
    requires: list[str] = []
    external: bool = False
    language: str = "python"  # picks the language adapter (ADR 0003)


class Node(Element):  # NOD-
    kind: Literal["device", "execution_env", "container", "database", "external"]
    parent: str | None = None
    image: str | None = None
    ports: list[str] = []
    env: dict[str, str] = {}
    healthcheck: str | None = None


class DeployArtifact(Element):  # ART-
    node: str
    manifests: list[str] = []  # CMP-…


class CommPath(Element):  # CPA-
    a: str
    b: str
    protocol: str
    port: int | None = None


# ---------- cross-cutting
class DesignDecision(Element):  # DEC-
    context: str
    options: list[str] = []
    choice: str
    consequences: str = ""
    affects: list[str] = []


class TestCase(Element):  # TST-
    verifies: list[str]  # REQ/AC/UC/SEQ/TRN
    level: Literal["unit", "integration", "scenario", "smoke", "regression", "strength"] = "unit"
    technique: str = ""  # e.g. boundary value, state transition
    oracle_ref: str | None = None  # AC-/BR- the expected values come from
    oracle_quote: str = ""  # exact text of the oracle
    inputs: dict[str, str] = {}
    expected_values: dict[str, str] = {}
    smoke: bool = False
    last_result: Literal["pass", "fail", "error", "not_run"] = "not_run"


class TicketEvent(Strict):
    ts: str
    state: str
    note: str = ""


TicketState = Literal["suggested", "open", "reproduced", "fixing", "verified", "closed", "rejected",
                      "cannot_reproduce", "undone"]


class ChangeRequest(Element):  # CR- — a maintenance ticket (ADR 0015)
    kind: Literal["requirement", "design", "code", "bug"]
    text: str
    seeds: list[str] = []
    impact: list[str] = []
    commit: str | None = None
    source: Literal["developer", "smoke_test", "test_run", "failure_analyst", "code_agent", "repair_agent",
                    "design_agent", "drift"] = "developer"
    state: TicketState = "open"
    target: str | None = None  # what the ticket is about: a REQ-…, a diagram key, a file in 03-code
    evidence: str = ""  # error output, failed checks, the failing regression test
    regression_test: str | None = None  # TST-… that reproduces a bug and stays (reproduce-first)
    history: list[TicketEvent] = []
    # change sets (ADR 0016): what the ticket touched, how big it is, and whether it is a redesign
    marks: dict[str, str] = {}  # element ID or "03-code/…" / "04-tests/…" -> new | changed | removed | suspect
    fundamental: bool = False
    impact_summary: str = ""
    blocked_by: str | None = None  # a bug waiting for the design ticket its fix needs (ADR 0035); re-queued after it
    suggested_kind: str | None = None  # the ChangeAnalyst or a path thinks the ticket is of another kind (ADR 0035)
    suggestion: str = ""  # why — shown to the developer, who confirms; never applied silently


class AcceptedDeviation(Element):  # DEV- — a drift finding the developer chose to keep
    finding: str
    refs: list[str] = []


class TraceLink(Strict):
    source: str
    target: str
    type: Literal["refines", "realises", "implements", "verifies", "deploys", "derives", "justifies", "changes"]
    origin: Literal["structural", "llm", "developer", "adapter"] = "llm"
    confidence: float = 1.0


class Meta(Strict):
    name: str
    counters: dict[str, int] = {}


class ProjectModel(Strict):
    schema_version: int = SCHEMA_VERSION
    meta: Meta
    requirements: dict[str, Requirement] = {}
    clarifications: dict[str, Clarification] = {}
    glossary: dict[str, GlossaryTerm] = {}
    rules: dict[str, BusinessRule] = {}
    actors: dict[str, Actor] = {}
    use_cases: dict[str, UseCase] = {}
    concepts: dict[str, DomainConcept] = {}
    domain_assocs: dict[str, DomainAssociation] = {}
    classes: dict[str, DesignClass] = {}
    associations: dict[str, Association] = {}
    enums: dict[str, Enumeration] = {}
    state_machines: dict[str, StateMachine] = {}
    sequences: dict[str, SequenceDiagram] = {}
    activities: dict[str, Activity] = {}
    components: dict[str, Component] = {}
    nodes: dict[str, Node] = {}
    artifacts: dict[str, DeployArtifact] = {}
    comm_paths: dict[str, CommPath] = {}
    decisions: dict[str, DesignDecision] = {}
    tests: dict[str, TestCase] = {}
    changes: dict[str, ChangeRequest] = {}
    deviations: dict[str, AcceptedDeviation] = {}
    traces: list[TraceLink] = Field(default_factory=list)

    @classmethod
    def empty(cls, name: str) -> "ProjectModel":
        return cls(meta=Meta(name=name))


# kind (as used in ModelOp.kind) -> (collection on ProjectModel, ID prefix)
KINDS: dict[str, tuple[str, str]] = {
    "requirement": ("requirements", "REQ"),
    "clarification": ("clarifications", "CLR"),
    "glossary_term": ("glossary", "TRM"),
    "business_rule": ("rules", "BR"),
    "actor": ("actors", "ACT"),
    "use_case": ("use_cases", "UC"),
    "domain_concept": ("concepts", "DOM"),
    "domain_association": ("domain_assocs", "DAS"),
    "design_class": ("classes", "CLS"),
    "association": ("associations", "ASC"),
    "enumeration": ("enums", "ENM"),
    "state_machine": ("state_machines", "SM"),
    "sequence": ("sequences", "SEQ"),
    "activity": ("activities", "ACTV"),
    "component": ("components", "CMP"),
    "node": ("nodes", "NOD"),
    "deploy_artifact": ("artifacts", "ART"),
    "comm_path": ("comm_paths", "CPA"),
    "design_decision": ("decisions", "DEC"),
    "test_case": ("tests", "TST"),
    "change_request": ("changes", "CR"),
    "accepted_deviation": ("deviations", "DEV"),
}

# kind of a nested element -> (parent kind, list field on the parent, ID prefix)
NESTED_KINDS: dict[str, tuple[str, str, str]] = {
    "acceptance_criterion": ("requirement", "acceptance", "AC"),
    "attribute": ("design_class", "attributes", "ATT"),
    "operation": ("design_class", "operations", "OP"),
    "state": ("state_machine", "states", "STA"),
    "transition": ("state_machine", "transitions", "TRN"),
    "participant": ("sequence", "participants", "PAR"),
    "message": ("sequence", "messages", "MSG"),
    "activity_node": ("activity", "nodes", "AN"),
}

# list field (anywhere inside an element) -> prefix for handles used as `id` of its items
FIELD_PREFIX: dict[str, str] = {field: prefix for _, field, prefix in NESTED_KINDS.values()}
COLLECTIONS: list[str] = [c for c, _ in KINDS.values()]
