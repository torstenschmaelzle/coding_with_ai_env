"""Bootstrap: Runs at application startup and seeds the staff account."""

from __future__ import annotations

from typing import TYPE_CHECKING
from app.room_status import RoomStatus

if TYPE_CHECKING:
    from app.booking_service import BookingService
from app.booking_service import BookingService


class Bootstrap:  # trace: CLS-011
    """Runs at application startup and seeds the staff account."""

    def __init__(self, service: BookingService | None = None) -> None:
        self.service = service if service is not None else BookingService()  # trace: ATT-029

    def startup(self) -> None:  # trace: OP-072
        """startup."""
        self.service.seed_staff()
        repository = self.service.repository
        if repository.find_room_by_name_ci("Lib 1") is None:
            repository.create_room("Lib 1", 4, "Level 2", "Quiet room", RoomStatus.ACTIVE)
        if repository.find_room_by_name_ci("Lib 2") is None:
            repository.create_room("Lib 2", 8, "Level 3", "Projector", RoomStatus.ACTIVE)
