"""BookingDTO: View data of one booking row on the my-bookings and staff-bookings pages."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.booking_status import BookingStatus


@dataclass
class BookingDTO:  # trace: CLS-027
    """View data of one booking row on the my-bookings and staff-bookings pages."""

    id: int  # trace: ATT-039
    student_username: str  # trace: ATT-029
    room_name: str  # trace: ATT-030
    date: date  # trace: ATT-031
    start_time: time  # trace: ATT-032
    end_time: time  # trace: ATT-033
    status: BookingStatus  # trace: ATT-034
