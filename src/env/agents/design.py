"""DesignAgent (P2): one view per call, domain-shaped drafts, deterministic builders (ADR 0013).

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
from env.llm.usage import ScopedPool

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


REVISE = ("The developer asks for a change to the EXISTING view below (see the context: current elements with their "
          "IDs). Return the COMPLETE view — unchanged elements too, with exactly the same names — changed only as "
          "asked; anything you leave out is removed.\nChange request: ")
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
        for cid in b.existing(c.class_ids, m.classes, "class", f"component {c.name}"):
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

    def __init__(self, llm: LLMClient, workers: int = 4):
        self.llm = llm
        self.workers = workers

    def generate(self, view: str, model: ProjectModel, description: str, feedback: str = "") -> ViewResult:
        schema = DRAFTS[view]
        if view == "sequences" and len(model.use_cases) > 1:
            return self._sequences_per_use_case(model, description, feedback)
        result = self.llm.call(self.name, load_prompt(f"design.{view}"), {
            "description": description, "context": context(model), "feedback": feedback or "(none)",
            "focus": "every use case"}, schema, phase=self.phase)
        return self._finish(view, result, model)

    def revise(self, view: str, model: ProjectModel, description: str, request: str,
               scope: set[str] | None = None, use_cases: list[str] | None = None) -> ViewResult:
        """Change an existing view as asked, as a delta that keeps IDs (`reconcile`). With `scope`, only those
        elements may change (one sequence diagram, one state machine); a sequence is regenerated for its use
        case only. With `use_cases` (sequences), only the sequences of those use cases are written — e.g. the one
        a new use case is missing — and no other sequence may change."""
        if view == "sequences" and use_cases:
            scope = set(scope or ()) | {s for s, x in model.sequences.items() if x.use_case in use_cases}
        feedback = REVISE + request + "\n\nThe view as it is now (PlantUML):\n" + "\n".join(
            render(k, model) for k in view_diagrams(view, model, scope or None))
        if view == "sequences" and (scope or use_cases):
            uids = sorted({model.sequences[s].use_case for s in scope if s in model.sequences} | set(use_cases or ()))
            r = self._sequences_per_use_case(model, description, feedback, uids)
        else:
            r = self.generate(view, model, description, feedback)
        delta = reconcile(model, r.patch, VIEW_KINDS[view], scope)
        if view == "sequences":  # a revision never deletes the sequence of a use case that still exists
            kept = [o.id for o in delta.ops if o.op == "remove" and o.kind == "sequence" and o.id in model.sequences
                    and model.sequences[o.id].use_case in model.use_cases and (scope is None or o.id not in scope)]
            delta.ops = [o for o in delta.ops if not (o.op == "remove" and o.id in kept)
                         and not (o.op == "unlink" and o.id in kept)]
            r.warnings += [f"{model.sequences[k].name}: the revision left this sequence out — kept (its use case "
                           f"{model.use_cases[model.sequences[k].use_case].name} still exists)" for k in kept]
        changed = sum(1 for o in delta.ops if o.op in ("add", "update", "remove"))
        delta.summary = f"{VIEW_TITLES[view]}: {changed} element(s) changed" if changed else \
            f"{VIEW_TITLES[view]}: nothing needed to change"
        return ViewResult(view, r.draft, delta, r.warnings, r.llm)

    def design_all(self, model: ProjectModel, description: str, request: str = "") -> LLMResult:
        """Lean mode: the whole design in ONE call — a first design, or a change to the existing one (then the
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

    def _finish(self, view: str, result: LLMResult, model: ProjectModel) -> ViewResult:
        b = BUILDERS[view](result.value, model)
        patch = ModelPatch(agent=self.name, phase=self.phase, ops=b.ops, provenance=result.provenance,
                           summary=f"{VIEW_TITLES[view]}: {sum(1 for o in b.ops if o.op == 'add')} element(s)")
        return ViewResult(view, result.value, patch, b.warnings, result)

    def _sequences_per_use_case(self, model: ProjectModel, description: str, feedback: str,
                                uids: list[str] | None = None) -> ViewResult:
        """One call per use case, in parallel: a single call for all of them produced a huge answer that
        took ~5 minutes (live run 2026-11-15); small answers are faster and fail independently.

        Each call keeps only the sequences of its own use case. Live run 2026-12-01: asked to revise ONLY one use
        case with the whole view in the prompt, the model answered with every use case's sequences; reconcile
        matched one per name and added the rest as near-duplicates."""
        prompt, ctx = load_prompt("design.sequences"), context(model)
        uids = [u for u in (sorted(model.use_cases) if uids is None else uids) if u in model.use_cases]

        def one(uid: str) -> LLMResult:
            return self.llm.call(self.name, prompt, {
                "description": description, "context": ctx, "feedback": feedback or "(none)",
                "focus": f"ONLY use case {uid} ({model.use_cases[uid].name})"}, SequenceDraft, phase=self.phase)

        with ScopedPool(max_workers=self.workers) as pool:
            results = list(pool.map(one, uids))
        kept, off = [], []
        for uid, r in zip(uids, results):
            for q in r.value.sequences:
                (kept if q.use_case_id == uid else off).append(q)
        merged = SequenceDraft(sequences=kept)
        total = LLMResult(merged, cached=all(r.cached for r in results), repairs=sum(r.repairs for r in results),
                          prompt_tokens=sum(r.prompt_tokens for r in results),
                          completion_tokens=sum(r.completion_tokens for r in results))
        out = self._finish("sequences", total, model)
        if off:
            out.warnings.append(f"dropped {len(off)} sequence(s) the model wrote for another use case than the "
                                f"one asked: {', '.join(sorted({f'{q.use_case_id} {q.name}' for q in off}))}")
        return out


class DesignConflicts(BaseModel):
    conflicts: list[dict] = []


def check_against_requirements(agent: "DesignAgent", model: ProjectModel, view: str, request: str,
                               scope: set[str] | None = None) -> tuple[list[dict], LLMResult]:
    """ADR 0016 §5: does a changed view contradict or go beyond an approved requirement? Unknown requirement IDs
    are kept as null (the conflict itself still counts)."""
    from env.agents.requirements import requirement_text
    reqs = "\n".join(requirement_text(model, rid) for rid, r in model.requirements.items() if r.status == "approved")
    r = agent.llm.call(agent.name, load_prompt("design.check"), {
        "requirements": reqs or "(none approved)", "request": request,
        "diagram": "\n".join(render(k, model) for k in view_diagrams(view, model, scope))}, DesignConflicts,
        phase=agent.phase)
    out = []
    for c in r.value.conflicts:
        kind = c.get("kind")
        if kind not in ("contradicts", "beyond"):
            continue
        rid = c.get("requirement")
        out.append({"requirement": rid if rid in model.requirements else None, "kind": kind,
                    "reason": str(c.get("reason", ""))[:300], "request": request[:500]})
    return out, r


class ViewRequest(BaseModel):
    view: str
    request: str


class DesignAssessment(BaseModel):
    views: list[ViewRequest] = []
    reason: str = ""


def assess_design_change(agent: "DesignAgent", model: ProjectModel, view: str | None, request: str, changes: str,
                         findings: list[str], tools=None) -> tuple[list[ViewRequest], str, LLMResult]:
    """ADR 0017: which OTHER views must change, and how, for a design change to stay consistent? `view` None = a
    design ticket without a target (every view may change). Unknown views and the changed view are dropped."""
    from env.render import diagrams
    from env.agents.registry import toolbox
    box, rounds = toolbox(agent.name, "assess", tools)  # tools: an env.tools.ToolContext (ADR 0018)
    design = "\n".join(render(k, model) for k, _, _ in diagrams(model))
    r = agent.llm.call(agent.name, load_prompt("design.assess"), {
        "view": VIEW_TITLES.get(view, "(none — a design ticket)") if view else "(none — a design ticket)",
        "request": request, "changes": changes or "(nothing yet)", "findings": "\n".join(findings) or "(none)",
        "design": design}, DesignAssessment, phase=agent.phase, tools=box, max_rounds=rounds)
    seen, out = set(), []
    for v in r.value.views:
        if v.view in VIEWS and v.view != view and v.view not in seen and v.request.strip():
            seen.add(v.view)
            out.append(v)
    return sorted(out, key=lambda x: VIEWS.index(x.view)), r.value.reason, r


# where a consistency finding is fixed (ADR 0017): the view whose revision closes the gap
FIXED_IN = {"L1": "classes", "L2": "deployment", "L4": "states", "L5": "sequences", "L6": "sequences",
            "COV-SEQ": "sequences",
            "COV-UC": "sequences", "COV-CMP": "deployment", "COV-REQ": "use_cases"}
