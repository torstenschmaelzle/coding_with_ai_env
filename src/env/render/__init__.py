"""Renderers: ProjectModel → PlantUML text → SVG (ADR 0006). Diagrams are always *generated* from the
model, never edited as the source of truth, so every view shows the same names for the same IDs."""

from .plantuml import VIEWS, diagrams, render
from .svg import RenderError, to_svg

__all__ = ["VIEWS", "diagrams", "render", "to_svg", "RenderError"]
