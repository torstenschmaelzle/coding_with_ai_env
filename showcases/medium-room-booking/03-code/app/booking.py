"""Booking: One student's reservation of one room for one slot; keeps its status after cancellation."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.booking_status import BookingStatus


@dataclass
class Booking:  # trace: CLS-002
    """One student's reservation of one room for one slot; keeps its status after cancellation."""

    id: int  # trace: ATT-025
    date: date  # trace: ATT-007
    start_time: time  # trace: ATT-008
    end_time: time  # trace: ATT-009
    status: BookingStatus  # trace: ATT-010
    student_username: str  # trace: ATT-026
    room_id: int  # trace: ATT-027
