"""Design class diagram (A7): classes with attributes and operations, enumerations, relationships."""

# implements: ENV-20

from env.artefacts.model import Association, DesignClass, ProjectModel, TypeRef

from .common import alias, color, link, text, wrap

ARROWS = {"association": "-->", "aggregation": "o-->", "composition": "*-->", "dependency": "..>"}


def type_label(t: TypeRef | None, names: dict[str, str] | None = None) -> str:
    """`names`: element ID → name. A type that refers to a model element shows its name, never its ID (run 13
    showed `role : ENM-001`)."""
    if t is None:
        return "None"
    names = names or {}
    name = names.get(t.ref or "") or names.get(t.name, t.name)
    return {"list": f"list[{name}]", "set": f"set[{name}]", "optional": f"Optional[{name}]"}.get(
        t.collection or "", name)


def _members(c: DesignClass, names: dict[str, str]) -> list[str]:
    # Static members carry the UML property string "{static}" in the label: PlantUML's {static} modifier
    # underlines the member, which is indistinguishable from the link underline.
    lines = []
    for a in c.attributes:
        prop = " {static}" if a.static else ""
        lines.append(f"  {{field}} {a.visibility} {link(a.id, f'{a.name} : {type_label(a.type, names)}{prop}')}")
    for o in c.operations:
        mods = "{abstract} " if o.abstract else ""
        prop = " {static}" if o.static else ""
        params = ", ".join(f"{p.name} : {type_label(p.type, names)}" for p in o.params)
        lines.append(f"  {{method}} {mods}{o.visibility} "
                     f"{link(o.id, f'{o.name}({params}) : {type_label(o.returns, names)}{prop}')}")
        if o.route:  # the designed web API (ADR 0032), on its own line: inline it made controllers very wide
            lines.append(f"  {{method}} <color:#5A6B82><plain>  → {text(o.route)}</plain></color>")
    return lines


def _head(cid: str, c: DesignClass, highlight_ids) -> str:
    keyword = {"interface": "interface", "abstract": "abstract class"}.get(c.stereotype or "", "class")
    stereo = f" <<{c.stereotype}>>" if c.stereotype and keyword == "class" else ""
    return f'{keyword} "{text(c.name)}" as {alias(cid)}{stereo} [[#{cid}]]{color(cid, highlight_ids)}'


def _relation(aid: str, a: Association) -> str:
    mult = lambda m: f' "{text(m)}"' if m else ""  # noqa: E731
    label = f" : {link(aid, a.label)}" if a.label else ""
    if a.kind == "dependency":
        return f"{alias(a.source)} ..> {alias(a.target)}{label}"
    return f"{alias(a.source)}{mult(a.mult_source)} {ARROWS[a.kind]}{mult(a.mult_target)} {alias(a.target)}{label}"


def render_classes(model: ProjectModel, highlight_ids=frozenset()) -> str:
    # readable at a glance: no "C"/"E" circles, white boxes with a tinted name row
    # (classAttributeIconSize 0 would show + - as text, but then PlantUML garbles the route lines)
    body = ["hide empty members", "hide circle",
            "skinparam class {", "  BackgroundColor #FFFFFF", "  BorderColor #7A869A", "  HeaderBackgroundColor #E8EEF6",
            "  FontStyle bold", "}", "skinparam nodesep 40", "skinparam ranksep 50"]
    for eid, e in sorted(model.enums.items()):
        body.append(f'enum "{text(e.name)}" as {alias(eid)} [[#{eid}]]{color(eid, highlight_ids)} {{')
        body += [f"  {text(lit)}" for lit in e.literals]
        body.append("}")
    names = {**{k: e.name for k, e in model.enums.items()}, **{k: c.name for k, c in model.classes.items()}}
    for cid, c in sorted(model.classes.items()):
        members = _members(c, names)
        body.append(_head(cid, c, highlight_ids) + (" {" if members else ""))
        if members:
            body += members + ["}"]
    for cid, c in sorted(model.classes.items()):
        body += [f"{alias(parent)} <|-- {alias(cid)}" for parent in c.generalises]
        body += [f"{alias(iface)} <|.. {alias(cid)}" for iface in c.implements]
    for aid, a in sorted(model.associations.items()):
        body.append(_relation(aid, a))
    return wrap(f"{model.meta.name} — design classes", body)
