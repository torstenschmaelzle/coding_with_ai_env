"""BoardSnapshot: The departures of one stop as last fetched, with fetch time, stale flag and error message."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.departure import Departure


@dataclass
class BoardSnapshot:  # trace: CLS-003
    """The departures of one stop as last fetched, with fetch time, stale flag and error message."""

    stop_id: str  # trace: ATT-020
    stale: bool  # trace: ATT-009
    station_name: str | None = None  # trace: ATT-007
    fetched_at: datetime | None = None  # trace: ATT-008
    error: str | None = None  # trace: ATT-010
    departures: list[Departure] = field(default_factory=list)  # trace: ATT-011
