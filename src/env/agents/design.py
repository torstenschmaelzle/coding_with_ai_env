"""DesignAgent (P2): the whole design in one call (ADR 0035), domain-shaped drafts, deterministic builders (ADR 0013).

Order: use cases → domain model → design classes → sequences → state machines → components/deployment.
Each view sees the model built so far *with real IDs* (`context()`), may reference existing IDs, and uses
its own short keys for new elements. `build_*` turns a draft into a `ModelPatch`: IDs are allocated by
code, every reference is resolved or dropped with a warning, and trace links are added here — the LLM
never writes patch syntax.
"""

# implements: ENV-20, ENV-24, NFR-01

import re
from dataclasses import dataclass, field
from typing import Callable, Literal

from pydantic import BaseModel

from env.artefacts.ids import is_id
from env.artefacts.model import ProjectModel
from env.artefacts.reconcile import reconcile
from env.render import render
from env.artefacts.ops import ModelOp, ModelPatch
from env.llm.client import LLMClient, LLMResult

from .prompts import load_prompt

VIEWS = ["use_cases", "domain", "classes", "sequences", "states", "deployment"]
# the model kinds each view creates: a revision of the view is reconciled against exactly these (ADR 0014)
VIEW_KINDS = {"use_cases": ["actor", "use_case"], "domain": ["domain_concept", "domain_association"],
              "classes": ["design_class", "association", "enumeration"], "sequences": ["sequence"],
              "states": ["state_machine"], "deployment": ["component", "node", "deploy_artifact", "comm_path"]}
def view_diagrams(view: str, model: ProjectModel, scope: set[str] | None = None) -> list[str]:
    """The diagram keys (as `env.render.render` takes them) that show one view, or the `scope` of it."""
    pick = lambda ids, prefix: [f"{prefix}:{i}" for i in sorted(ids) if scope is None or i in scope]
    return {"use_cases": ["use_case"], "domain": ["domain"], "classes": ["class"],
            "sequences": pick(model.sequences, "sequence"), "states": pick(model.state_machines, "state"),
            "deployment": ["component", "deployment"]}[view]


VIEW_TITLES = {"use_cases": "Use cases", "domain": "Domain model", "classes": "Design classes",
               "sequences": "Sequence diagrams", "states": "State machines", "deployment": "Components & deployment"}


# ---------------------------------------------------------------- draft schemas (what the LLM writes)
class DActor(BaseModel):
    key: str
    name: str
    kind: Literal["human", "system", "time"] = "human"


class DUseCase(BaseModel):
    key: str
    name: str
    description: str = ""
    primary_actor: str
    secondary_actors: list[str] = []
    pre: str = ""
    post: str = ""
    main_flow: list[str] = []
    alt_flows: dict[str, list[str]] = {}
    includes: list[str] = []
    requirement_ids: list[str] = []


class UseCaseDraft(BaseModel):
    actors: list[DActor]
    use_cases: list[DUseCase]


class DConcept(BaseModel):
    key: str
    name: str
    description: str = ""
    attributes: list[str] = []
    requirement_ids: list[str] = []


class DDomainAssoc(BaseModel):
    source: str
    target: str
    label: str = ""
    mult_source: str = "1"
    mult_target: str = "*"


class DomainDraft(BaseModel):
    concepts: list[DConcept]
    associations: list[DDomainAssoc] = []


class DType(BaseModel):
    type: str
    collection: Literal["list", "set", "optional"] | None = None


class DAttribute(DType):
    name: str
    visibility: Literal["+", "-", "#", "~"] = "-"


class DParam(DType):
    name: str


class DOperation(BaseModel):
    name: str
    params: list[DParam] = []
    returns: DType | None = None
    visibility: Literal["+", "-", "#", "~"] = "+"
    static: bool = False
    rule_ids: list[str] = []
    requirement_ids: list[str] = []
    route: str | None = None  # "METHOD /path" for an operation of a web controller (ADR 0032)


class DClass(BaseModel):
    key: str
    name: str
    description: str = ""
    stereotype: Literal["entity", "service", "controller", "repository", "interface", "abstract", "dto"] | None = None
    concept_id: str | None = None
    attributes: list[DAttribute] = []
    operations: list[DOperation] = []
    generalises: list[str] = []
    requirement_ids: list[str] = []


class DEnum(BaseModel):
    key: str
    name: str
    literals: list[str]


class DAssoc(BaseModel):
    source: str
    target: str
    kind: Literal["association", "aggregation", "composition", "dependency"] = "association"
    label: str = ""
    mult_source: str = "1"
    mult_target: str = "*"


class ClassDraft(BaseModel):
    enums: list[DEnum] = []
    classes: list[DClass]
    associations: list[DAssoc] = []


class DParticipant(BaseModel):
    key: str
    ref: str  # ACT- or CLS- id


class DMessage(BaseModel):
    source: str  # participant key
    target: str
    operation: str | None = None  # operation name on the target class
    kind: Literal["sync", "async", "return", "create", "self"] = "sync"
    args: str = ""
    alt_group: str | None = None
    alt_guard: str | None = None
    rule_id: str | None = None


class DSequence(BaseModel):
    use_case_id: str
    name: str
    scenario: str = "main"
    participants: list[DParticipant]
    messages: list[DMessage]


class SequenceDraft(BaseModel):
    sequences: list[DSequence]


class DTransition(BaseModel):
    source: str
    target: str
    trigger: str = ""
    guard_rule_id: str | None = None
    effect_operation: str | None = None


class DStateMachine(BaseModel):
    name: str
    class_id: str
    status_enum_id: str | None = None
    states: list[str]
    initial: str
    finals: list[str] = []
    transitions: list[DTransition] = []


class StateDraft(BaseModel):
    machines: list[DStateMachine] = []


class DComponent(BaseModel):
    key: str
    name: str
    description: str = ""
    class_ids: list[str] = []
    provides: list[str] = []
    requires: list[str] = []
    external: bool = False


class DNode(BaseModel):
    key: str
    name: str
    kind: Literal["device", "execution_env", "container", "database", "external"]
    parent: str | None = None
    image: str | None = None
    ports: list[str] = []
    env: dict[str, str] = {}
    healthcheck: str | None = None


class DArtifact(BaseModel):
    key: str
    name: str
    node: str
    components: list[str] = []


class DCommPath(BaseModel):
    a: str
    b: str
    protocol: str
    port: int | None = None


class DeploymentDraft(BaseModel):
    components: list[DComponent]
    nodes: list[DNode]
    artifacts: list[DArtifact] = []
    comm_paths: list[DCommPath] = []


DRAFTS: dict[str, type[BaseModel]] = {"use_cases": UseCaseDraft, "domain": DomainDraft, "classes": ClassDraft,
                                      "sequences": SequenceDraft, "states": StateDraft, "deployment": DeploymentDraft}


class Verdict(BaseModel):
    """Whose fault a finding is, as the DesignAgent judges it (lean mode): it fixes the design, or says why the
    requirement or the check is wrong — it never edits requirements and is never sent twice for the same finding."""
    finding: str
    fault: Literal["design", "requirement", "check"] = "design"
    reason: str = ""


class FullDesignDraft(BaseModel):
    """The whole design in one answer (lean mode): one draft per view; cross-view references use the keys."""
    use_cases: UseCaseDraft
    domain: DomainDraft
    classes: ClassDraft
    sequences: SequenceDraft = SequenceDraft(sequences=[])
    states: StateDraft = StateDraft()
    deployment: DeploymentDraft
    verdicts: list[Verdict] = []


def _resolve(ref: str | None, keys: dict[str, str], pools: list[dict]) -> str | None:
    """A reference in a one-call draft → a model ID: an existing ID stays; a key becomes the ID of the element
    with that key's name (the view it belongs to was applied just before)."""
    if not ref:
        return ref
    if any(ref in pool for pool in pools):
        return ref
    name = keys.get(ref)
    if name is None:
        return ref  # unknown: the builder drops it with a warning
    want = _norm(name)
    return next((i for pool in pools for i, e in pool.items() if _norm(getattr(e, "name", "")) == want), ref)


def resolve_view(view: str, full: FullDesignDraft, m: ProjectModel) -> BaseModel:
    """The draft of one view with its references to EARLIER views turned into the IDs those views got in `m`."""
    key_names: dict[str, str] = {}
    for x in [*full.use_cases.actors, *full.use_cases.use_cases, *full.domain.concepts, *full.classes.classes,
              *full.classes.enums]:
        key_names.setdefault(x.key, x.name)  # a repeated key: the builders keep the first one too
    if view == "classes":
        d = full.classes.model_copy(deep=True)
        for c in d.classes:
            c.concept_id = _resolve(c.concept_id, key_names, [m.concepts])
        return d
    if view == "sequences":
        d = full.sequences.model_copy(deep=True)
        for s in d.sequences:
            s.use_case_id = _resolve(s.use_case_id, key_names, [m.use_cases]) or s.use_case_id
            for p in s.participants:
                p.ref = _resolve(p.ref, key_names, [m.actors, m.classes, m.components]) or p.ref
        return d
    if view == "states":
        d = full.states.model_copy(deep=True)
        for sm in d.machines:
            sm.class_id = _resolve(sm.class_id, key_names, [m.classes]) or sm.class_id
            sm.status_enum_id = _resolve(sm.status_enum_id, key_names, [m.enums])
        return d
    if view == "deployment":
        d = full.deployment.model_copy(deep=True)
        for c in d.components:
            c.class_ids = [_resolve(i, key_names, [m.classes]) or i for i in c.class_ids]
        return d
    return getattr(full, view)


# ---------------------------------------------------------------- context the LLM sees (compact, with IDs)
def context(model: ProjectModel) -> str:
    """Compact text view of everything designed so far, with IDs to reference."""
    out: list[str] = []
    if model.requirements:
        out.append("Requirements:")
        for rid, r in model.requirements.items():
            out.append(f"- {rid} [{r.kind}] {r.name}: {r.description}")
            out += [f"    {a.id}: given {a.given}; when {a.when}; then {a.then}" for a in r.acceptance]
    if model.rules:
        out.append("Business rules:")
        out += [f"- {bid} {b.name}: {b.condition}" for bid, b in model.rules.items()]
    if model.actors:
        out.append("Actors: " + "; ".join(f"{aid} {a.name}" for aid, a in model.actors.items()))
    if model.use_cases:
        out.append("Use cases:")
        out += [f"- {uid} {u.name} (actor {u.primary_actor})" for uid, u in model.use_cases.items()]
    if model.concepts:
        out.append("Domain concepts:")
        out += [f"- {cid} {c.name} ({', '.join(c.attributes)})" for cid, c in model.concepts.items()]
    if model.enums:
        out.append("Enumerations:")
        out += [f"- {eid} {e.name} = {', '.join(e.literals)}" for eid, e in model.enums.items()]
    if model.classes:
        out.append("Design classes:")
        for cid, c in model.classes.items():
            ops = ", ".join(f"{o.name}({', '.join(p.name for p in o.params)})" for o in c.operations)
            attrs = ", ".join(f"{a.name}: {a.type.name}" for a in c.attributes)
            out.append(f"- {cid} {c.name} <<{c.stereotype or 'class'}>> attributes: {attrs or '-'}; operations: {ops or '-'}")
    if model.sequences:
        out.append("Sequence diagrams: " + "; ".join(f"{s.id} {s.name} ({s.use_case})" for s in model.sequences.values()))
    return "\n".join(out) or "(nothing designed yet)"


# ---------------------------------------------------------------- builders (deterministic)
@dataclass
class Build:
    ops: list[ModelOp] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def add(self, kind: str, handle: str, fields: dict, reason: str) -> None:
        self.ops.append(ModelOp(op="add", kind=kind, id=handle, fields=fields, reason=reason))

    def link(self, source: str, target: str, type_: str, reason: str) -> None:
        self.ops.append(ModelOp(op="link", kind="trace", id=source, reason=reason,
                                fields={"target": target, "type": type_, "origin": "llm"}))

    def existing(self, ids: list[str], pool, what: str, owner: str) -> list[str]:
        ok = [i for i in ids if i in pool]
        for i in ids:
            if i not in pool:
                self.warnings.append(f"{owner}: unknown {what} {i!r} dropped")
        return ok


def _unique(items: list, what: str, b: Build, attr: str = "key") -> list:
    """The LLM sometimes repeats a key; keep the first, report the rest (a duplicate handle breaks the patch)."""
    seen, out = set(), []
    for item in items:
        k = getattr(item, attr)
        if k in seen:
            b.warnings.append(f"duplicate {what} {k!r} dropped")
            continue
        seen.add(k)
        out.append(item)
    return out


def _handle(prefix: str, key: str) -> str:
    return "$" + prefix + "_" + (re.sub(r"[^A-Za-z0-9_]", "_", key) or "x")


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def build_use_cases(d: UseCaseDraft, m: ProjectModel) -> Build:
    b = Build()
    d = UseCaseDraft(actors=_unique(d.actors, "actor", b), use_cases=_unique(d.use_cases, "use case", b))
    actors = {a.key: _handle("act", a.key) for a in d.actors}
    for a in d.actors:
        b.add("actor", actors[a.key], {"name": a.name, "kind": a.kind}, "actor of the system")
    ucs = {u.key: _handle("uc", u.key) for u in d.use_cases}
    for u in d.use_cases:
        if u.primary_actor not in actors:
            b.warnings.append(f"use case {u.name}: unknown actor {u.primary_actor!r}; first actor used")
        primary = actors.get(u.primary_actor) or next(iter(actors.values()), None)
        if primary is None:
            b.warnings.append(f"use case {u.name}: no actors at all, dropped")
            continue
        steps = lambda xs: [{"n": str(i + 1), "text": t} for i, t in enumerate(xs)]  # noqa: E731
        b.add("use_case", ucs[u.key], {
            "name": u.name, "description": u.description, "primary_actor": primary,
            "secondary_actors": [actors[s] for s in u.secondary_actors if s in actors],
            "pre": u.pre, "post": u.post, "main_flow": steps(u.main_flow),
            "alt_flows": {k: steps(v) for k, v in u.alt_flows.items()},
            "includes": [ucs[i] for i in u.includes if i in ucs]}, "use case derived from requirements")
        for rid in b.existing(u.requirement_ids, m.requirements, "requirement", f"use case {u.name}"):
            b.link(ucs[u.key], rid, "realises", f"{u.name} realises {rid}")
    covered = {o.fields["target"] for o in b.ops if o.op == "link"}
    for rid, r in m.requirements.items():
        if r.kind == "functional" and rid not in covered:
            b.warnings.append(f"{rid} ({r.name}) is not realised by any use case")
    return b


def build_domain(d: DomainDraft, m: ProjectModel) -> Build:
    b = Build()
    d = DomainDraft(concepts=_unique(d.concepts, "concept", b), associations=d.associations)
    keys = {c.key: _handle("dom", c.key) for c in d.concepts}
    for c in d.concepts:
        b.add("domain_concept", keys[c.key], {"name": c.name, "description": c.description,
                                               "attributes": c.attributes}, "concept of the domain")
        for rid in b.existing(c.requirement_ids, m.requirements, "requirement", f"concept {c.name}"):
            b.link(keys[c.key], rid, "refines", f"{c.name} is needed by {rid}")
    for i, a in enumerate(d.associations):
        if a.source not in keys or a.target not in keys:
            b.warnings.append(f"domain association {a.source}–{a.target}: unknown concept, dropped")
            continue
        b.add("domain_association", f"$das_{i}", {"name": a.label or f"{a.source}-{a.target}", "source": keys[a.source],
                                                 "target": keys[a.target], "label": a.label,
                                                 "mult_source": a.mult_source, "mult_target": a.mult_target},
              "relationship between concepts")
    return b


def _route(route: str | None) -> str | None:
    """" get /api/rooms " -> "GET /api/rooms"; whatever is not "METHOD /path" is kept as written for the API rule."""
    parts = (route or "").split()
    if len(parts) == 2 and parts[1].startswith("/"):
        return f"{parts[0].upper()} {parts[1]}"
    return (route or "").strip() or None


def build_classes(d: ClassDraft, m: ProjectModel) -> Build:
    b = Build()
    d = ClassDraft(enums=_unique(d.enums, "enumeration", b), classes=_unique(d.classes, "class", b),
                   associations=d.associations)
    enums = {e.key: _handle("enm", e.key) for e in d.enums}
    classes = {c.key: _handle("cls", c.key) for c in d.classes}
    by_name = {_norm(c.name): classes[c.key] for c in d.classes} | {_norm(e.name): enums[e.key] for e in d.enums}
    by_name |= {_norm(k): v for k, v in (classes | enums).items()}

    def tref(t: DType) -> dict:
        ref = by_name.get(_norm(t.type))
        return {"name": t.type, "ref": ref, "collection": t.collection}

    for e in d.enums:
        b.add("enumeration", enums[e.key], {"name": e.name, "literals": e.literals}, "status / kind values")
    for c in d.classes:
        concept = c.concept_id if c.concept_id in m.concepts else None
        if c.concept_id and not concept:
            b.warnings.append(f"class {c.name}: unknown concept {c.concept_id!r} dropped")
        ops = []
        for j, o in enumerate(c.operations):
            rules = b.existing(o.rule_ids, m.rules, "business rule", f"{c.name}.{o.name}")
            ops.append({"id": _handle("op", f"{c.key}_{j}"), "name": o.name, "visibility": o.visibility,
                        "static": o.static, "rule_refs": rules,
                        "route": _route(o.route),
                        "params": [{"name": p.name, "type": tref(p)} for p in o.params],
                        "returns": tref(o.returns) if o.returns else None})
        b.add("design_class", classes[c.key], {
            "name": c.name, "description": c.description, "stereotype": c.stereotype, "realises_concept": concept,
            "attributes": [{"id": _handle("att", f"{c.key}_{j}"), "name": a.name, "type": tref(a),
                            "visibility": a.visibility} for j, a in enumerate(c.attributes)],
            "operations": ops, "generalises": [classes[g] for g in c.generalises if g in classes],
            "technical": not (c.requirement_ids or concept)}, "class of the design")
        for rid in b.existing(c.requirement_ids, m.requirements, "requirement", f"class {c.name}"):
            b.link(classes[c.key], rid, "realises", f"{c.name} implements behaviour of {rid}")
        for j, o in enumerate(c.operations):
            for rid in b.existing(o.requirement_ids, m.requirements, "requirement", f"{c.name}.{o.name}"):
                b.link(_handle("op", f"{c.key}_{j}"), rid, "realises", f"{c.name}.{o.name} realises {rid}")
    for i, a in enumerate(d.associations):
        src, tgt = classes.get(a.source) or by_name.get(_norm(a.source)), classes.get(a.target) or by_name.get(_norm(a.target))
        # a class may point at an enumeration (Expense → Category); live run 2026-12-03 dropped those as "unknown"
        bad = next((end for end, h in ((a.source, src), (a.target, tgt)) if not h), None)
        if bad or not src.startswith("$cls") or not tgt.startswith(("$cls", "$enm")):
            b.warnings.append(f"association {a.source}–{a.target}: " + (
                f"{bad} is no class or enumeration of the draft" if bad else "it must start at a class") + ", dropped")
            continue
        b.add("association", f"$asc_{i}", {"name": a.label or f"{a.source}-{a.target}", "kind": a.kind, "source": src,
                                          "target": tgt, "label": a.label, "mult_source": a.mult_source,
                                          "mult_target": a.mult_target}, "relationship between classes")
    return b


def _op_by_name(m: ProjectModel, class_id: str, name: str | None) -> str | None:
    if not name or class_id not in m.classes:
        return None
    wanted = _norm(name.split(".")[-1].split("(")[0])
    return next((o.id for o in m.classes[class_id].operations if _norm(o.name) == wanted), None)


def _group_label(group: str | None) -> str | None:
    """An alt group is a label, not an element: a label shaped like an ID ("ALT-001", live run 1 Dec) would be taken
    for a reference to a missing element and refuse the whole sequence. Same grouping, neutral spelling."""
    return group.lower().replace("-", "_") if group and is_id(group) else group


def build_sequences(d: SequenceDraft, m: ProjectModel) -> Build:
    b = Build()
    for i, s in enumerate(d.sequences):
        if s.use_case_id not in m.use_cases:
            b.warnings.append(f"sequence {s.name}: unknown use case {s.use_case_id!r}, dropped")
            continue
        parts, refs = [], {}
        for p in _unique(s.participants, f"participant in {s.name}", b):
            if p.ref in m.actors or p.ref in m.classes or p.ref in m.components:
                h = _handle("par", f"{i}_{p.key}")
                parts.append({"id": h, "ref": p.ref})
                refs[p.key] = (h, p.ref)
            else:
                b.warnings.append(f"sequence {s.name}: participant {p.key} refers to unknown {p.ref!r}, dropped")
        msgs = []
        for j, msg in enumerate(s.messages):
            if msg.source not in refs or msg.target not in refs:
                b.warnings.append(f"sequence {s.name}: message {j + 1} between unknown participants, dropped")
                continue
            op = _op_by_name(m, refs[msg.target][1], msg.operation)
            if msg.operation and not op and msg.kind not in ("return", "self", "create"):
                b.warnings.append(f"sequence {s.name}: {msg.operation!r} is not an operation of "
                                  f"{refs[msg.target][1]} — shown as text")
            rule = msg.rule_id if msg.rule_id in m.rules else None
            msgs.append({"id": _handle("msg", f"{i}_{j}"), "source": refs[msg.source][0],
                         "target": refs[msg.target][0], "op_ref": op, "kind": msg.kind,
                         "args": msg.args if op else (msg.operation or msg.args), "rule_ref": rule,
                         "alt_group": _group_label(msg.alt_group), "alt_guard": msg.alt_guard})
        h = _handle("seq", str(i))
        b.add("sequence", h, {"name": s.name, "use_case": s.use_case_id, "scenario": s.scenario,
                              "participants": parts, "messages": msgs}, f"scenario of {s.use_case_id}")
        b.link(h, s.use_case_id, "refines", f"{s.name} details {s.use_case_id}")
    for uid, u in m.use_cases.items():
        if not any(s.use_case_id == uid for s in d.sequences):
            b.warnings.append(f"{uid} ({u.name}) has no sequence diagram")
    return b


def build_states(d: StateDraft, m: ProjectModel) -> Build:
    b = Build()
    for i, sm in enumerate(d.machines):
        if sm.class_id not in m.classes:
            b.warnings.append(f"state machine {sm.name}: unknown class {sm.class_id!r}, dropped")
            continue
        enum = sm.status_enum_id if sm.status_enum_id in m.enums else None
        literals = set(m.enums[enum].literals) if enum else set()
        states = {s: _handle("sta", f"{i}_{s}") for s in dict.fromkeys(sm.states)}
        if sm.initial not in states:
            b.warnings.append(f"state machine {sm.name}: initial state {sm.initial!r} unknown, dropped")
            continue
        trans = []
        for j, t in enumerate(sm.transitions):
            if "[*]" in (t.source, t.target):  # the UML start/end pseudo-state: the start is `initial`, no state
                continue  # (tic-tac-toe 2026-12-12: four `[*]→…` transitions were reported as unknown states)
            if t.source not in states or t.target not in states:
                b.warnings.append(f"state machine {sm.name}: transition {t.source}→{t.target} unknown state, dropped")
                continue
            trans.append({"id": _handle("trn", f"{i}_{j}"), "source": states[t.source], "target": states[t.target],
                          "trigger": t.trigger, "guard_rule": t.guard_rule_id if t.guard_rule_id in m.rules else None,
                          "effect_op": _op_by_name(m, sm.class_id, t.effect_operation)})
        b.add("state_machine", _handle("sm", str(i)), {
            "name": sm.name, "context_class": sm.class_id, "status_enum": enum,
            "states": [{"id": h, "name": s, "literal": s if s in literals else None} for s, h in states.items()],
            "transitions": trans, "initial": states[sm.initial],
            "finals": [states[f] for f in sm.finals if f in states]}, f"lifecycle of {sm.class_id}")
        if enum and set(states) != literals:
            b.warnings.append(f"state machine {sm.name}: states {sorted(states)} differ from {enum} {sorted(literals)}")
    return b


def build_deployment(d: DeploymentDraft, m: ProjectModel) -> Build:
    b = Build()
    d = DeploymentDraft(components=_unique(d.components, "component", b), nodes=_unique(d.nodes, "node", b),
                        artifacts=_unique(d.artifacts, "artifact", b), comm_paths=d.comm_paths)
    comps = {c.key: _handle("cmp", c.key) for c in d.components}
    nodes = {n.key: _handle("nod", n.key) for n in d.nodes}
    for c in d.components:
        b.add("component", comps[c.key], {"name": c.name, "description": c.description, "provides": c.provides,
                                           "requires": c.requires, "external": c.external}, "building block")
        # an enumeration listed in a component is not lost: enums have no component of their own and go where their
        # classes are; it was reported as "unknown class 'ENM-001' dropped" 7 times in one room booking run
        members = [i for i in c.class_ids if i not in m.enums]
        for cid in b.existing(members, m.classes, "class", f"component {c.name}"):
            b.ops.append(ModelOp(op="update", kind="design_class", id=cid, fields={"component": comps[c.key]},
                                 reason=f"{cid} belongs to {c.name}"))
    for n in d.nodes:
        b.add("node", nodes[n.key], {"name": n.name, "kind": n.kind, "parent": None, "image": n.image,
                                      "ports": n.ports, "env": n.env, "healthcheck": n.healthcheck}, "where it runs")
    for n in d.nodes:
        if n.parent in nodes:
            b.ops.append(ModelOp(op="update", kind="node", id=nodes[n.key], fields={"parent": nodes[n.parent]},
                                 reason="nested node"))
    for i, a in enumerate(d.artifacts):
        if a.node not in nodes:
            b.warnings.append(f"artifact {a.name}: unknown node {a.node!r}, dropped")
            continue
        h = _handle("art", a.key)
        b.add("deploy_artifact", h, {"name": a.name, "node": nodes[a.node],
                                     "manifests": [comps[c] for c in a.components if c in comps]}, "deployable unit")
        for c in a.components:
            if c in comps:
                b.link(h, comps[c], "deploys", f"{a.name} deploys {c}")
    for i, p in enumerate(d.comm_paths):
        ends = [nodes.get(p.a) or comps.get(p.a), nodes.get(p.b) or comps.get(p.b)]
        if not all(ends):
            b.warnings.append(f"communication path {p.a}–{p.b}: unknown end, dropped")
            continue
        b.add("comm_path", f"$cpa_{i}", {"name": f"{p.a}-{p.b}", "a": ends[0], "b": ends[1],
                                        "protocol": p.protocol, "port": p.port}, "communication path")
    unplaced = [cid for cid in m.classes if cid not in {c for dc in d.components for c in dc.class_ids}]
    if unplaced:
        b.warnings.append(f"classes in no component: {', '.join(unplaced)}")
    return b


BUILDERS: dict[str, Callable[[BaseModel, ProjectModel], Build]] = {
    "use_cases": build_use_cases, "domain": build_domain, "classes": build_classes,
    "sequences": build_sequences, "states": build_states, "deployment": build_deployment}


@dataclass
class ViewResult:
    view: str
    draft: BaseModel
    patch: ModelPatch
    warnings: list[str]
    llm: LLMResult


class DesignAgent:
    name = "DesignAgent"
    phase = "P2"

    def __init__(self, llm: LLMClient):
        self.llm = llm

    def design_all(self, model: ProjectModel, description: str, request: str = "") -> LLMResult:
        """The whole design in ONE call (ADR 0033) — a first design, or a change to the existing one (then the
        current design goes along as PlantUML and the answer is the complete design, changed as asked)."""
        from env.render import diagrams
        design = "\n".join(render(k, model) for k, _, _ in diagrams(model)) if model.use_cases else "(none)"
        return self.llm.call(self.name, load_prompt("design.all"), {
            "description": description, "context": context(model), "design": design,
            "feedback": request or "(none)"}, FullDesignDraft, phase=self.phase)

    def build_view(self, view: str, full: FullDesignDraft, model: ProjectModel, llm: LLMResult,
                   revise: bool) -> ViewResult:
        """One view of a one-call design as a patch on `model` (the earlier views already applied). A change is
        reconciled against the view's elements, so everything that keeps its name keeps its ID."""
        draft = resolve_view(view, full, model)
        b = BUILDERS[view](draft, model)
        patch = ModelPatch(agent=self.name, phase=self.phase, ops=b.ops, provenance=llm.provenance,
                           summary=f"{VIEW_TITLES[view]}: {sum(1 for o in b.ops if o.op == 'add')} element(s)")
        warnings = [w for w in b.warnings if not w.endswith("has no sequence diagram")]  # one main sequence
        if revise:
            patch = reconcile(model, patch, VIEW_KINDS[view], None)
            changed = sum(1 for o in patch.ops if o.op in ("add", "update", "remove"))
            patch.summary = f"{VIEW_TITLES[view]}: {changed} element(s) changed" if changed else \
                f"{VIEW_TITLES[view]}: nothing needed to change"
        return ViewResult(view, draft, patch, warnings, llm)

# where a consistency finding is fixed (ADR 0017): the view whose revision closes the gap
FIXED_IN = {"L1": "classes", "L2": "deployment", "L4": "states", "L5": "sequences", "L6": "sequences",
            "COV-SEQ": "sequences",
            "COV-UC": "sequences", "COV-CMP": "deployment", "COV-REQ": "use_cases"}
