"""Booking: One student's reservation of one room; knows its end and whether it overlaps another slot."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING
from datetime import datetime, timedelta

if TYPE_CHECKING:
    from app.booking_status import BookingStatus


@dataclass
class Booking:  # trace: CLS-002
    """One student's reservation of one room; knows its end and whether it overlaps another slot."""

    id: int  # trace: ATT-006
    room_id: int  # trace: ATT-007
    user_id: int  # trace: ATT-008
    start: datetime  # trace: ATT-009
    duration_minutes: int  # trace: ATT-010
    status: BookingStatus  # trace: ATT-011

    def end(self) -> datetime:  # trace: OP-001
        """end."""
        return self.start + timedelta(minutes=self.duration_minutes)

    def overlaps(self, other_start: datetime, other_minutes: int) -> bool:  # trace: OP-002
        """overlaps (rules: BR-005, BR-006)."""
        other_end = other_start + timedelta(minutes=other_minutes)
        return self.start < other_end and other_start < self.end()
