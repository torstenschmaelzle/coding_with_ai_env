"""Booking: A reservation of one room by one account for a start and end time."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.booking_status import BookingStatus


@dataclass
class Booking:  # trace: CLS-003
    """A reservation of one room by one account for a start and end time."""

    id: int  # trace: ATT-011
    account_id: int  # trace: ATT-012
    room_id: int  # trace: ATT-013
    start: datetime  # trace: ATT-014
    end: datetime  # trace: ATT-015
    status: BookingStatus  # trace: ATT-016
