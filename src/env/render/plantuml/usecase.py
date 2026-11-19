"""Use case diagram (A5): actors, use cases inside the system boundary, include/extend."""

# implements: ENV-20

from env.artefacts.model import ProjectModel

from .common import alias, color, text, wrap


def render_use_cases(model: ProjectModel, highlight_ids=frozenset()) -> str:
    body = ["left to right direction", "skinparam packageStyle rectangle"]
    for aid, a in sorted(model.actors.items()):
        stereo = f" <<{a.kind}>>" if a.kind != "human" else ""
        body.append(f'actor "{text(a.name)}" as {alias(aid)}{stereo} [[#{aid}]]{color(aid, highlight_ids)}')
    body.append(f'rectangle "{text(model.meta.name)}" {{')
    for uid, u in sorted(model.use_cases.items()):
        body.append(f'  usecase "{text(u.name)}" as {alias(uid)} [[#{uid}]]{color(uid, highlight_ids)}')
    body.append("}")
    for uid, u in sorted(model.use_cases.items()):
        body.append(f"{alias(u.primary_actor)} --> {alias(uid)}")
        for s in u.secondary_actors:
            body.append(f"{alias(uid)} --> {alias(s)}")
        for inc in u.includes:
            body.append(f"{alias(uid)} ..> {alias(inc)} : <<include>>")
        for ext in u.extends:
            body.append(f"{alias(uid)} ..> {alias(ext)} : <<extend>>")
    return wrap(f"{model.meta.name} — use cases", body)
