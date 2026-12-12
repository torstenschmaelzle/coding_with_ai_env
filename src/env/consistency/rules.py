"""The consistency pass (ADR 0017, project brief §6): Lakeside L1, L2, L4, L5, L6 and coverage, deterministic.

A diagram set describes one system only if its views agree. Each rule only looks at views that have been
generated (on the first pass, "every use case has a sequence" is not asked before the sequences exist). A finding
names the elements it is about; the P2 review shows it on every diagram that shows one of them and blocks
approving that diagram until it is fixed or accepted with a note (`AcceptedDeviation`, DEV-…). L3 ("no diagram
contradicts a constraint") needs judgement and stays the DesignAgent's requirements check.

L6 (ours, live run 2026-12-03): what a sequence returns for a call is what the class diagram declares the
operation returns. The expense tracker's design said `add_expense -> Expense` in the class diagram and "return
PageView" in its sequence; the code followed one view, the tests both, and 22 tests could never pass.
"""

# implements: ENV-24, ENV-22

import re
from dataclasses import dataclass

from env.artefacts.model import ProjectModel

DATA_ONLY = ("entity", "dto")  # classes that only carry data: not expected to appear in a sequence


@dataclass(frozen=True)
class RuleFinding:
    rule: str  # L1 | L2 | L4 | L5 | L6 | API | COV-SEQ | COV-CMP | COV-UC | COV-REQ
    ids: tuple[str, ...]  # the elements it is about (the first one is where it is fixed)
    message: str

    @property
    def key(self) -> str:
        """Stable identity, so an accepted finding stays accepted until the elements change."""
        return f"{self.rule}:{'+'.join(self.ids)}"


def _has(generated, *views) -> bool:
    return generated is None or all(v in generated for v in views)


def check(model: ProjectModel, generated: list[str] | None = None, accepted: set[str] | None = None) -> list[RuleFinding]:
    """Every open finding over the generated views (None = all views), minus those accepted with a note."""
    out: list[RuleFinding] = []
    ops = {o.id: cid for cid, c in model.classes.items() for o in c.operations}
    in_sequences: set[str] = set()
    actors_in_sequences: set[str] = set()
    for s in model.sequences.values():
        refs = {p.id: p.ref for p in s.participants}
        in_sequences |= {r for r in refs.values() if r in model.classes}
        actors_in_sequences |= {r for r in refs.values() if r in model.actors}
        in_sequences |= {ops[m.op_ref] for m in s.messages if m.op_ref in ops}

    if _has(generated, "states", "classes"):  # L1: a guard rule is also enforced where the behaviour lives
        enforced = {r for c in model.classes.values() for o in c.operations for r in o.rule_refs}
        enforced |= {m.rule_ref for s in model.sequences.values() for m in s.messages if m.rule_ref}
        for sid, sm in model.state_machines.items():
            for t in sm.transitions:
                if t.guard_rule and t.guard_rule not in enforced and t.guard_rule in model.rules:
                    out.append(RuleFinding("L1", (sid, t.guard_rule), f"{sm.name}: the guard {t.guard_rule} "
                                           f"({model.rules[t.guard_rule].name}) is enforced by no operation or message"))
    if _has(generated, "sequences", "deployment"):  # L2: sequence participants run somewhere
        for cid in sorted(c for c in in_sequences if c in model.classes):
            c = model.classes[cid]
            if not c.component or c.component not in model.components:
                out.append(RuleFinding("L2", (cid,), f"{c.name} takes part in a sequence but is in no component"))
        deployed = {m for a in model.artifacts.values() if a.node in model.nodes for m in a.manifests}
        for kid, k in model.components.items():
            if kid not in deployed and not k.external:
                out.append(RuleFinding("L2", (kid,), f"component {k.name} is deployed on no node"))
    if _has(generated, "states"):  # L4: states = status enum literals
        for sid, sm in model.state_machines.items():
            enum = model.enums.get(sm.status_enum or "")
            if enum:
                states = {st.literal or st.name for st in sm.states}
                if states != set(enum.literals):
                    out.append(RuleFinding("L4", (sid, enum.id), f"{sm.name} has states {sorted(states)} but "
                                           f"{enum.name} has {sorted(enum.literals)}"))
    if _has(generated, "use_cases", "sequences"):  # L5: every use-case actor appears in the dynamic diagrams
        used = {a for u in model.use_cases.values() for a in [u.primary_actor, *u.secondary_actors] if a in model.actors}
        for aid in sorted(used - actors_in_sequences):
            out.append(RuleFinding("L5", (aid,), f"actor {model.actors[aid].name} appears in no sequence diagram"))
        covered = {s.use_case for s in model.sequences.values()}
        for uid, u in model.use_cases.items():  # coverage: every use case has a sequence
            if uid not in covered:
                out.append(RuleFinding("COV-UC", (uid,), f"use case {u.name} has no sequence diagram"))
    if _has(generated, "classes", "sequences"):  # L6: a sequence returns what the operation declares
        out += _return_types(model)
    if _has(generated, "classes"):  # API: the web API is designed, one route per controller operation (ADR 0032)
        out += _routes(model)
    if _has(generated, "classes", "sequences"):  # coverage: behaviour is used somewhere
        for cid, c in model.classes.items():
            if c.operations and c.stereotype not in DATA_ONLY and not c.technical and cid not in in_sequences:
                out.append(RuleFinding("COV-SEQ", (cid,), f"{c.name} has operations but appears in no sequence"))
    if _has(generated, "classes", "deployment"):
        for cid, c in model.classes.items():
            if not c.component:
                out.append(RuleFinding("COV-CMP", (cid,), f"{c.name} is in no component"))
    if _has(generated, "use_cases", "classes"):  # coverage: every functional requirement reaches the design
        design = {*model.use_cases, *model.classes, *model.concepts, *model.sequences, *ops}
        traced = {t.target for t in model.traces if t.source in design}
        for rid, r in model.requirements.items():
            if r.kind == "functional" and rid not in traced:
                out.append(RuleFinding("COV-REQ", (rid,), f"{rid} {r.name} is realised by no design element"))
    accepted = accepted or set()
    return [f for f in out if f.key not in accepted]


ROUTE = re.compile(r"^(GET|POST|PUT|PATCH|DELETE) (/[^\s]*)$", re.I)


def route_key(route: str) -> str | None:
    """"get /api/x/{id}" -> "GET /api/x/{}" (parameter names do not make two routes different); None if malformed."""
    m = ROUTE.match((route or "").strip())
    return f"{m.group(1).upper()} {re.sub(r'{[^}]*}', '{}', m.group(2).rstrip('/') or '/')}" if m else None


def _routes(model: ProjectModel) -> list[RuleFinding]:
    """API. In a design with routes (a web app), every public operation of a «controller» has one, written
    "METHOD /path"; no route twice; every {parameter} in the path is a parameter of the operation."""
    ctrl = [(cid, c) for cid, c in sorted(model.classes.items()) if c.stereotype == "controller"]
    if not any(o.route for _, c in ctrl for o in c.operations):
        return []  # no routes at all: not a web design (a CLI app's controllers have none)
    out, seen = [], {}
    for cid, c in ctrl:
        for o in c.operations:
            if o.visibility != "+" or o.name == "__init__":  # the constructor is wiring, not an endpoint
                continue
            if not o.route:
                out.append(RuleFinding("API", (cid, o.id), f"{c.name}.{o.name} has no route: every operation of a "
                                       "controller in a web app needs one (\"METHOD /path\")"))
                continue
            key = route_key(o.route)
            if key is None:
                out.append(RuleFinding("API", (cid, o.id), f"{c.name}.{o.name}: route {o.route!r} is not "
                                       "\"METHOD /path\" (GET, POST, PUT, PATCH or DELETE)"))
                continue
            if key in seen:
                out.append(RuleFinding("API", (cid, o.id), f"{c.name}.{o.name}: route {key} is used twice (also by "
                                       f"{seen[key]}); one route serves one operation"))
            seen.setdefault(key, f"{c.name}.{o.name}")
            names = {p.name for p in o.params}
            for p in re.findall(r"{([^}]*)}", o.route):
                if p not in names:
                    out.append(RuleFinding("API", (cid, o.id), f"{c.name}.{o.name}: the route's {{{p}}} is not a "
                                           "parameter of the operation"))
    return out


WORD = re.compile(r"[A-Za-z_]\w*")
ERROR = re.compile(r"(Error|Exception)$")
# What a return arrow may say to be compared: a type or a variable ("Booking", "list[Room]", "page"). A sentence
# ("error: Booking not found", "ValidationException: Booking duration …") names a class in its text, not a return.
TYPE_LABEL = re.compile(r"^\s*[A-Za-z_][\w.]*(\[[\w., |]+\])?\s*$")


def _type_name(model: ProjectModel, ref: str) -> str:
    """A declared type may be held as an element ID (CLS-…, ENM-…): compared by its name, since the arrow says the
    name (2026-12-12: every return of a model class was reported as wrong)."""
    el = model.classes.get(ref) or model.enums.get(ref)
    return el.name if el else ref


def _return_types(model: ProjectModel) -> list[RuleFinding]:
    """L6. A return arrow answers the latest open call between the same two participants; when its label names a
    model type (a class or an enum), that type must be the one the called operation declares. A label that is a
    variable ("page", "rejected") names no type, one that names an error (…Error, …Exception) shows a raise, and a
    sentence ("error: Booking not found") is text; none of them is compared. One finding per operation and sequence."""
    types = {c.name for c in model.classes.values()} | {e.name for e in model.enums.values()}
    types = {t for t in types if not ERROR.search(t)}  # a return arrow labelled with an error is a raise, not a value
    op_of = {o.id: (cid, o) for cid, c in model.classes.items() for o in c.operations}
    wrong: dict[tuple[str, str, str], tuple[set[str], list[str]]] = {}  # (SEQ, CLS, OP) -> (types said, MSG ids)
    for sid, s in model.sequences.items():
        calls: list[tuple[str, str, str]] = []  # (caller, callee, OP-…) still waiting for an answer
        for msg in s.messages:
            if msg.kind in ("sync", "async") and msg.op_ref in op_of:
                calls.append((msg.source, msg.target, msg.op_ref))
            elif msg.kind == "return":
                if not TYPE_LABEL.match(msg.args or ""):
                    continue
                call = next((c for c in reversed(calls) if (c[1], c[0]) == (msg.source, msg.target)), None)
                said = set(WORD.findall(msg.args)) & types
                if call and said:
                    cid, op = op_of[call[2]]
                    if not said & set(WORD.findall(_type_name(model, op.returns.name) if op.returns else "None")):
                        seen = wrong.setdefault((sid, cid, op.id), (set(), []))
                        seen[0].update(said)
                        seen[1].append(msg.id)
    out = []
    for (sid, cid, oid), (said, msgs) in wrong.items():
        op = op_of[oid][1]
        declared = "None" if op.returns is None else \
            f"{op.returns.collection}[{_type_name(model, op.returns.name)}]" if op.returns.collection else \
            _type_name(model, op.returns.name)
        out.append(RuleFinding("L6", (sid, cid, oid), f"{model.sequences[sid].name}: {model.classes[cid].name}."
                               f"{op.name} answers its caller with {', '.join(sorted(said))} (message"
                               f"{'s' if len(msgs) > 1 else ''} {', '.join(msgs)}), but the class diagram declares "
                               f"{op.name}(…) -> {declared}. Code and tests are built from both views, so they cannot "
                               "agree: the sequence must return what the operation declares (or the operation must "
                               "change)"))
    return out


def accepted_keys(model: ProjectModel) -> set[str]:
    """Findings the developer kept on purpose (AcceptedDeviation.finding holds the finding's key)."""
    return {d.finding for d in model.deviations.values()}
