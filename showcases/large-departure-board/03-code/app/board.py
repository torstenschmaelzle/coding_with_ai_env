"""Board: Board for a stop with its departures, last update time and staleness flag. is_fresh(now, max_age_seconds) returns True when the board's age is strictly less than max_age_seconds, so a board is refetched once its age reaches 30 s (BR-005)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.stop import Stop
    from app.departure import Departure
    from app.clock_cls_008 import Clock


def _seconds_between(later: datetime, earlier: datetime) -> float:
    """Seconds from earlier to later, tolerating a naive/aware mismatch."""
    if (later.tzinfo is None) != (earlier.tzinfo is None):
        later = later.replace(tzinfo=None)
        earlier = earlier.replace(tzinfo=None)
    return (later - earlier).total_seconds()


@dataclass
class Board:  # trace: CLS-003
    """Board for a stop with its departures, last update time and staleness flag. is_fresh(now, max_age_seconds) returns True when the board's age is strictly less than max_age_seconds, so a board is refetched once its age reaches 30 s (BR-005)."""

    stop: Stop  # trace: ATT-019
    stale: bool  # trace: ATT-011
    departures: list[Departure] = field(default_factory=list)  # trace: ATT-009
    last_updated: datetime | None = None  # trace: ATT-010

    def is_empty(self) -> bool:  # trace: OP-005
        """is_empty."""
        return not self.departures

    def is_unavailable(self) -> bool:  # trace: OP-028
        """is_unavailable."""
        return bool(self.stale) and self.last_updated is None

    def is_fresh(self, now: datetime, max_age_seconds: int) -> bool:  # trace: OP-018
        """is_fresh (rules: BR-005)."""
        if self.last_updated is None:
            return False
        return _seconds_between(now, self.last_updated) < max_age_seconds

    def to_dict(self, now: datetime, clock: Clock) -> dict:  # trace: OP-019
        """to_dict (rules: BR-011)."""
        return {
            "stop": self.stop.name,
            "departures": [d.to_dict(now, clock) for d in self.departures],
            "last_updated": clock.format_time(self.last_updated) if self.last_updated is not None else None,
            "stale": bool(self.stale),
        }
