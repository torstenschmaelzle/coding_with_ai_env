"""Domain model (A6): conceptual classes — business vocabulary only, no types, no methods (course style)."""

# implements: ENV-20

from env.artefacts.model import ProjectModel

from .common import alias, color, link, text, wrap


def render_domain(model: ProjectModel, highlight_ids=frozenset()) -> str:
    body = ["hide circle", "hide methods", "hide empty members"]
    for cid, c in sorted(model.concepts.items()):
        attrs = [f"  {text(a)}" for a in c.attributes]
        body.append(f'class "{text(c.name)}" as {alias(cid)} [[#{cid}]]{color(cid, highlight_ids)}'
                    + (" {" if attrs else ""))
        if attrs:
            body += attrs + ["}"]
    for aid, a in sorted(model.domain_assocs.items()):
        label = f" : {link(aid, a.label)}" if a.label else ""
        body.append(f'{alias(a.source)} "{text(a.mult_source)}" -- "{text(a.mult_target)}" {alias(a.target)}{label}')
    return wrap(f"{model.meta.name} — domain model", body)
