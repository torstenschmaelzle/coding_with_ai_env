"""Sequence diagrams (A8): one per `SequenceDiagram`; participants and messages reference model IDs.

A message that calls an operation shows the operation's *current* name (looked up by `op_ref`), so a
rename in the class diagram appears here on the next render (P3 consistency). Messages sharing an
`alt_group` form one `alt … else … end` fragment; a business rule checked by a message is shown by ID.
"""

# implements: ENV-20, ENV-22

from env.artefacts.model import Message, ProjectModel, SequenceDiagram

from .common import alias, guard, link, text, wrap

ARROW = {"sync": "->", "async": "->>", "return": "-->", "create": "->", "self": "->"}


def _participant_name(model: ProjectModel, ref: str) -> tuple[str, str]:
    if ref in model.actors:
        return "actor", model.actors[ref].name
    if ref in model.classes:
        return "participant", model.classes[ref].name
    if ref in model.components:
        return "participant", model.components[ref].name
    return "participant", ref


def _op_name(model: ProjectModel, op_ref: str | None) -> str | None:
    for c in model.classes.values():
        for o in c.operations:
            if o.id == op_ref:
                return o.name
    return None


def _route(model: ProjectModel, m: Message) -> str | None:
    return next((o.route for c in model.classes.values() for o in c.operations if o.id == m.op_ref and o.route), None)


def _label(model: ProjectModel, m: Message) -> str:
    op = _op_name(model, m.op_ref)
    label = f"{op}({m.args})" if op else (m.args or ("<<create>>" if m.kind == "create" else ""))
    if m.rule_ref:
        label += f" ‹{m.rule_ref}›"
    return label


def render_sequence(model: ProjectModel, seq: SequenceDiagram, highlight_ids=frozenset()) -> str:
    body = ["autoactivate off", "hide footbox"]
    created = {m.target for m in seq.messages if m.kind == "create"}
    decl = {}
    for p in seq.participants:
        keyword, name = _participant_name(model, p.ref)
        hl = " #FFF3B0" if p.ref in highlight_ids or p.id in highlight_ids else ""
        decl[p.id] = f'{keyword} "{text(name)}" as {alias(p.id)} [[#{p.ref}]]{hl}'
        if p.id not in created:  # created participants appear where they are created (PlantUML drops their link)
            body.append(decl[p.id])
    actors = {p.id for p in seq.participants if p.ref in model.actors}
    open_group: str | None = None
    current: str | None = None
    for m in seq.messages:
        if m.alt_group != open_group:
            if open_group:
                body.append("end")
            open_group, current = m.alt_group, None
            if m.alt_group:
                body.append(f"alt {guard(m.alt_guard or m.alt_group)}")
                current = m.alt_guard
        elif m.alt_group and m.alt_guard != current:
            body.append(f"else {guard(m.alt_guard or '')}")
            current = m.alt_guard
        if m.kind == "create" and m.target in decl:
            body.append(f"create {decl.pop(m.target)}")
        target = m.source if m.kind == "self" else m.target
        label = _label(model, m)
        hl = " #FFF3B0" if m.id in highlight_ids or m.op_ref in highlight_ids else ""
        line = f"{alias(m.source)} {ARROW[m.kind]} {alias(target)}"
        route = _route(model, m) if m.source in actors else None  # the request that starts it, as on the wire
        if route:
            body.append(f"{line} : <color:#5A6B82><plain>{text(route)}</plain></color>\\n{link(m.id, label)}")
        else:
            body.append(f"{line} : {link(m.id, label)}" if label else line)
        if hl:
            body.append(f"note right{hl}: {m.id}")
    if open_group:
        body.append("end")
    uc = model.use_cases.get(seq.use_case)
    suffix = f" ({uc.name})" if uc and uc.name != seq.name else ""
    return wrap(f"{seq.name}{suffix} — {seq.id}", body)
