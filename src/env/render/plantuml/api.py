"""API routes (the web API contract): one row per designed route, with the operation it calls and the requirements
that operation traces to. The routes are design data on the controller's operations (ADR 0032); the class diagram
shows the methods without URLs, this view and the sequence diagrams show the routes."""

# implements: ENV-20

from env.artefacts.model import ProjectModel

from .common import link, text, wrap


def routes(model: ProjectModel) -> list[tuple[str, str, str, str, str, list[str]]]:
    """(method, path, OP id, Class.operation, class id, requirement ids), sorted by path then method."""
    reqs: dict[str, set[str]] = {}
    for t in model.traces:
        for a, b in ((t.source, t.target), (t.target, t.source)):
            if a.startswith("OP-") and b.startswith("REQ-"):
                reqs.setdefault(a, set()).add(b)
    out = []
    for cid, c in model.classes.items():
        for o in c.operations:
            if o.route:
                method, _, path = o.route.strip().partition(" ")
                out.append((method.upper(), path.strip() or "/", o.id, f"{c.name}.{o.name}", cid,
                            sorted(reqs.get(o.id, set()))))
    return sorted(out, key=lambda r: (r[1], r[0]))


METHOD_COLOR = {"GET": "#15803D", "POST": "#1D4ED8", "PUT": "#9A5B00", "PATCH": "#9A5B00", "DELETE": "#B42318"}


def render_api(model: ProjectModel, highlight_ids=frozenset()) -> str:
    head = "<#E8EEF6>"
    rows = [f"|= {head} Method  |= {head} Path  |= {head} Operation  |= {head} Requirements  |"]
    for method, path, oid, name, cid, req in routes(model):
        bg = "<#FFF3B0>" if oid in highlight_ids or cid in highlight_ids else ""
        col = METHOD_COLOR.get(method, "#333333")
        rows.append(f"|{bg} <color:{col}>**{method}**</color>  |{bg} <plain>{text(path)}</plain>  |{bg} "
                    f"{link(oid, name)}  |{bg} {', '.join(req) or '—'}  |")
    body = ["skinparam legendBackgroundColor #FFFFFF", "skinparam legendBorderColor #FFFFFF",
            "skinparam legendFontSize 14", "legend top left", *rows, "endlegend"]
    return wrap(f"{model.meta.name} — API routes ({len(rows) - 1})", body)
