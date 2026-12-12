"""StopCatalog: The static catalog of the five built-in St. Gallen stops; resolves a stop id to a Stop or to nothing."""

from __future__ import annotations

from typing import TYPE_CHECKING
from app.stop import Stop

if TYPE_CHECKING:
    from app.stop import Stop


class StopCatalog:  # trace: CLS-018
    """The static catalog of the five built-in St. Gallen stops; resolves a stop id to a Stop or to nothing."""

    def list_stops(self) -> list[Stop]:  # trace: OP-030
        """list_stops (rules: BR-001)."""
        return list(self._stops)

    def find(self, stop_id: str) -> Stop | None:  # trace: OP-031
        """find (rules: BR-001)."""
        if stop_id is None:
            return None
        for s in self._stops:
            if s.id == stop_id:
                return s
        return None

    def __init__(self) -> None:
        self._stops = [
            Stop("bahnhof", "St. Gallen"),
            Stop("marktplatz", "St. Gallen, Marktplatz"),
            Stop("universitaet", "St. Gallen, Universität"),
            Stop("bahnhof-bus", "St. Gallen, Bahnhof"),
            Stop("bruggen", "St. Gallen Bruggen"),
        ]
