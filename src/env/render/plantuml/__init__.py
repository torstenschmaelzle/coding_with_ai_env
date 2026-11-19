"""`render(view, model, highlight_ids) -> PlantUML text` (contract from the round-2 artefact review)."""

from env.artefacts.model import ProjectModel

from .classes import render_classes
from .usecase import render_use_cases

VIEWS = {"use_case": render_use_cases, "class": render_classes}


def render(view: str, model: ProjectModel, highlight_ids=frozenset()) -> str:
    if view not in VIEWS:
        raise ValueError(f"unknown view {view!r}; available: {', '.join(VIEWS)}")
    return VIEWS[view](model, frozenset(highlight_ids))
