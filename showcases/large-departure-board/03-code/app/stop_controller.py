"""StopController: Serves the start page with the five built-in stops and their board links."""

from __future__ import annotations

from typing import TYPE_CHECKING
from app.web.render import render

if TYPE_CHECKING:
    from app.stop_catalog import StopCatalog
from app.stop_catalog import StopCatalog


class StopController:  # trace: CLS-011
    """Serves the start page with the five built-in stops and their board links."""

    def __init__(self, stop_catalog: StopCatalog | None = None) -> None:
        self.stop_catalog = stop_catalog if stop_catalog is not None else StopCatalog()

    def show_index(self) -> str:  # trace: OP-028
        """show_index (rules: BR-001) — route: GET /."""
        stops = self.stop_catalog.list_stops()
        return render("index.html", stops=stops)
