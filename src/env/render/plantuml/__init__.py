"""`render(view, model, highlight_ids) -> PlantUML text` (contract from the round-2 artefact review).

Views with one diagram per model: use_case, domain, class, component, deployment. Sequence diagrams and
state machines exist once per element: `render("sequence:SEQ-001", model)`. `diagrams(model)` lists every
diagram that has content, in 4+1 order, for the UI tabs.
"""

from env.artefacts.model import ProjectModel

from .api import render_api, routes
from .classes import render_classes
from .component import render_components
from .deployment import render_deployment
from .domain import render_domain
from .sequence import render_sequence
from .state import render_state_machine
from .usecase import render_use_cases

VIEWS = {"use_case": render_use_cases, "domain": render_domain, "class": render_classes,
         "component": render_components, "deployment": render_deployment, "api": render_api}


def render(view: str, model: ProjectModel, highlight_ids=frozenset()) -> str:
    hl = frozenset(highlight_ids)
    kind, _, eid = view.partition(":")
    if kind == "sequence" and eid in model.sequences:
        return render_sequence(model, model.sequences[eid], hl)
    if kind == "state" and eid in model.state_machines:
        return render_state_machine(model, model.state_machines[eid], hl)
    if view not in VIEWS:
        raise ValueError(f"unknown view {view!r}; available: {', '.join(VIEWS)}, sequence:SEQ-…, state:SM-…")
    return VIEWS[view](model, hl)


def diagrams(model: ProjectModel) -> list[tuple[str, str, str]]:
    """(view key, 4+1 view, title) for every diagram with content."""
    out = []
    if model.use_cases:
        out.append(("use_case", "Scenarios", "Use cases"))
    if model.concepts:
        out.append(("domain", "Logical", "Domain model"))
    if model.classes:
        out.append(("class", "Logical", "Design classes"))
    out += [(f"state:{sid}", "Logical", s.name) for sid, s in sorted(model.state_machines.items())]
    out += [(f"sequence:{sid}", "Process", s.name) for sid, s in sorted(model.sequences.items())]
    if model.components:
        out.append(("component", "Development", "Components"))
    if routes(model):
        out.append(("api", "Development", "API routes"))
    if model.nodes:
        out.append(("deployment", "Physical", "Deployment"))
    return out
