"""Room: A bookable group study room with a soft-delete status."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.room_status import RoomStatus


@dataclass
class Room:  # trace: CLS-002
    """A bookable group study room with a soft-delete status."""

    id: int  # trace: ATT-005
    name: str  # trace: ATT-006
    capacity: int  # trace: ATT-007
    location: str  # trace: ATT-008
    description: str  # trace: ATT-009
    status: RoomStatus  # trace: ATT-010
