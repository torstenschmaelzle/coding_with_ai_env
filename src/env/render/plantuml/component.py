"""Component diagram (A11): building blocks with provided (lollipop) and required («use») interfaces."""

# implements: ENV-20

from env.artefacts.model import ProjectModel

from .common import alias, color, text, wrap


def _iface_alias(name: str) -> str:
    return "I_" + "".join(ch if ch.isalnum() else "_" for ch in name)


def render_components(model: ProjectModel, highlight_ids=frozenset()) -> str:
    """The interfaces a component provides are listed inside it; a required interface is an arrow to the component
    that provides it, labelled with the interface(s). One lollipop per interface put every label in one row on top
    of each other (room booking run 13)."""
    body = []
    provider: dict[str, str] = {}
    for cid, c in sorted(model.components.items()):
        for name in c.provides:
            provider.setdefault(name, cid)
    api = {}  # the web API a component serves: its classes' routes (listed in the API routes view)
    for k in model.classes.values():
        n = sum(1 for o in k.operations if o.route)
        if n and k.component:
            api[k.component] = api.get(k.component, 0) + n
    for cid, c in sorted(model.components.items()):
        stereo = " <<external>>" if c.external else ""
        offers = ([f"HTTP API ({api[cid]} routes)"] if cid in api else []) + list(c.provides)
        label = text(c.name) + ("\\n<size:12>//provides: " + text(", ".join(offers)) + "//</size>"
                                if offers else "")
        body.append(f'component "{label}" as {alias(cid)}{stereo} [[#{cid}]]{color(cid, highlight_ids)}')
    uses: dict[tuple[str, str], list[str]] = {}
    for cid, c in sorted(model.components.items()):
        for name in c.requires:
            target = provider.get(name)
            if target and target != cid:
                uses.setdefault((cid, alias(target)), []).append(name)
            elif not target:  # provided by nothing modelled: the interface on its own
                body.append(f'interface "{text(name)}" as {_iface_alias(name)}')
                uses.setdefault((cid, _iface_alias(name)), []).append(name)
    for (cid, target), names in sorted(uses.items()):
        body.append(f"{alias(cid)} ..> {target} : <<use>>\\n{text(', '.join(names))}")
    return wrap(f"{model.meta.name} — components", body)
