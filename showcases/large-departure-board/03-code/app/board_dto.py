"""BoardDTO: JSON shape of a board: stop id as string, snake_case fields, departures as DepartureDTO list."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.departure_dto import DepartureDTO


@dataclass
class BoardDTO:  # trace: CLS-021
    """JSON shape of a board: stop id as string, snake_case fields, departures as DepartureDTO list."""

    stop: str  # trace: ATT-050
    last_updated: str  # trace: ATT-052
    stale: bool  # trace: ATT-053
    departures: list[DepartureDTO] = field(default_factory=list)  # trace: ATT-051
    error: str | None = None  # trace: ATT-054
