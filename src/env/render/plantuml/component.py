"""Component diagram (A11): building blocks with provided (lollipop) and required («use») interfaces."""

# implements: ENV-20

from env.artefacts.model import ProjectModel

from .common import alias, color, text, wrap


def _iface_alias(name: str) -> str:
    return "I_" + "".join(ch if ch.isalnum() else "_" for ch in name)


def render_components(model: ProjectModel, highlight_ids=frozenset()) -> str:
    body = []
    provided: dict[str, str] = {}
    for cid, c in sorted(model.components.items()):
        stereo = " <<external>>" if c.external else ""
        body.append(f'component "{text(c.name)}" as {alias(cid)}{stereo} [[#{cid}]]{color(cid, highlight_ids)}')
        for name in c.provides:
            provided.setdefault(name, cid)
    for name in sorted(provided):
        body.append(f'interface "{text(name)}" as {_iface_alias(name)}')
        body.append(f"{alias(provided[name])} - {_iface_alias(name)}")
    for cid, c in sorted(model.components.items()):
        for name in c.requires:
            if name in provided:
                body.append(f"{alias(cid)} ..> {_iface_alias(name)} : <<use>>")
            else:
                body.append(f'interface "{text(name)}" as {_iface_alias(name)}')
                body.append(f"{alias(cid)} ..> {_iface_alias(name)} : <<use>>")
                provided[name] = cid
    return wrap(f"{model.meta.name} — components", body)
