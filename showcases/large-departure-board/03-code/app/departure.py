"""Departure: One scheduled departure with its line, destination, scheduled time and cancellation flag."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING
import math

if TYPE_CHECKING:
    from app.clock_cls_008 import Clock


def _seconds_between(later: datetime, earlier: datetime) -> float:
    """Seconds from earlier to later, tolerating a naive/aware mismatch."""
    if (later.tzinfo is None) != (earlier.tzinfo is None):
        later = later.replace(tzinfo=None)
        earlier = earlier.replace(tzinfo=None)
    return (later - earlier).total_seconds()


@dataclass
class Departure:  # trace: CLS-002
    """One scheduled departure with its line, destination, scheduled time and cancellation flag."""

    line: str  # trace: ATT-004
    destination: str  # trace: ATT-005
    scheduled_time: datetime  # trace: ATT-006
    cancelled: bool  # trace: ATT-007

    def is_upcoming(self, now: datetime) -> bool:  # trace: OP-002
        """is_upcoming (rules: BR-007)."""
        return _seconds_between(self.scheduled_time, now) >= 0

    def countdown(self, now: datetime) -> int:  # trace: OP-003
        """countdown (rules: BR-008)."""
        seconds = _seconds_between(self.scheduled_time, now)
        return int(math.floor(seconds / 60.0))

    def display_time(self, clock: Clock) -> str:  # trace: OP-004
        """display_time (rules: BR-011)."""
        return clock.format_time(self.scheduled_time)

    def to_dict(self, now: datetime, clock: Clock) -> dict:  # trace: OP-017
        """to_dict (rules: BR-008, BR-011)."""
        return {
            "line": self.line,
            "destination": self.destination,
            "time": self.display_time(clock),
            "countdown": self.countdown(now),
            "cancelled": bool(self.cancelled),
        }
