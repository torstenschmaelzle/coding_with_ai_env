"""Design class diagram (A7): classes with attributes and operations, enumerations, relationships."""

# implements: ENV-20

from env.artefacts.model import Association, DesignClass, ProjectModel, TypeRef

from .common import alias, color, link, text, wrap

ARROWS = {"association": "-->", "aggregation": "o-->", "composition": "*-->", "dependency": "..>"}


def type_label(t: TypeRef | None) -> str:
    if t is None:
        return "None"
    return {"list": f"list[{t.name}]", "set": f"set[{t.name}]", "optional": f"Optional[{t.name}]"}.get(
        t.collection or "", t.name)


def _members(c: DesignClass) -> list[str]:
    # Static members carry the UML property string "{static}" in the label: PlantUML's {static} modifier
    # underlines the member, which is indistinguishable from the link underline.
    lines = []
    for a in c.attributes:
        prop = " {static}" if a.static else ""
        lines.append(f"  {{field}} {a.visibility} {link(a.id, f'{a.name} : {type_label(a.type)}{prop}')}")
    for o in c.operations:
        mods = "{abstract} " if o.abstract else ""
        prop = " {static}" if o.static else ""
        params = ", ".join(f"{p.name} : {type_label(p.type)}" for p in o.params)
        route = f"  [{o.route}]" if o.route else ""  # the designed web API (ADR 0032)
        lines.append(f"  {{method}} {mods}{o.visibility} "
                     f"{link(o.id, f'{o.name}({params}) : {type_label(o.returns)}{prop}{route}')}")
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
    body = ["hide empty members"]
    for eid, e in sorted(model.enums.items()):
        body.append(f'enum "{text(e.name)}" as {alias(eid)} [[#{eid}]]{color(eid, highlight_ids)} {{')
        body += [f"  {text(lit)}" for lit in e.literals]
        body.append("}")
    for cid, c in sorted(model.classes.items()):
        members = _members(c)
        body.append(_head(cid, c, highlight_ids) + (" {" if members else ""))
        if members:
            body += members + ["}"]
    for cid, c in sorted(model.classes.items()):
        body += [f"{alias(parent)} <|-- {alias(cid)}" for parent in c.generalises]
        body += [f"{alias(iface)} <|.. {alias(cid)}" for iface in c.implements]
    for aid, a in sorted(model.associations.items()):
        body.append(_relation(aid, a))
    return wrap(f"{model.meta.name} — design classes", body)
