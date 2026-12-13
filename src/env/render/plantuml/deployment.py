"""Deployment diagram (A12): nodes (nested), the artifacts placed on them, labelled communication paths."""

# implements: ENV-20, ENV-50

from env.artefacts.model import Node, ProjectModel

from .common import alias, color, text, wrap

KEYWORD = {"device": ("node", " <<device>>"), "execution_env": ("node", " <<execution environment>>"),
           "container": ("node", " <<container>>"), "database": ("database", ""), "external": ("cloud", "")}


def render_deployment(model: ProjectModel, highlight_ids=frozenset()) -> str:
    children: dict[str | None, list[str]] = {}
    for nid, n in sorted(model.nodes.items()):
        children.setdefault(n.parent if n.parent in model.nodes else None, []).append(nid)
    arts: dict[str, list[str]] = {}
    for aid, a in sorted(model.artifacts.items()):
        arts.setdefault(a.node, []).append(aid)

    def node(nid: str, depth: int) -> list[str]:
        n: Node = model.nodes[nid]
        keyword, stereo = KEYWORD[n.kind]
        pad = "  " * depth
        detail = ", ".join(x for x in [n.image or "", " ".join(n.ports)] if x)
        name = text(n.name + (f" ({detail})" if detail else ""))
        inner = []
        for aid in arts.get(nid, []):
            a = model.artifacts[aid]
            comps = ", ".join(model.components[c].name for c in a.manifests if c in model.components)
            # the components it manifests go inside the artifact: a note beside it overlapped the node border
            label = text(a.name) + (f"\\n<size:12>//manifests: {text(comps)}//</size>" if comps else "")
            inner.append(f'{pad}  artifact "{label}" as {alias(aid)} [[#{aid}]]{color(aid, highlight_ids)}')
        for child in children.get(nid, []):
            inner += node(child, depth + 1)
        head = f'{pad}{keyword} "{name}" as {alias(nid)}{stereo} [[#{nid}]]{color(nid, highlight_ids)}'
        return [head + " {", *inner, pad + "}"] if inner else [head]

    body = ["top to bottom direction"]
    for root in children.get(None, []):
        body += node(root, 0)
    for pid, p in sorted(model.comm_paths.items()):
        if p.a not in model.nodes or p.b not in model.nodes:
            continue  # a link between components is drawn in the component diagram, not as loose circles here
        label = text(f"{p.protocol}" + (f" :{p.port}" if p.port else ""))
        body.append(f"{alias(p.a)} -- {alias(p.b)} : {label}")
    return wrap(f"{model.meta.name} — deployment", body)
