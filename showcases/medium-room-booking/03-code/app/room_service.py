"""RoomService: Owns the room field rules, the case-insensitive name uniqueness and the deactivate/reactivate behaviour."""

from __future__ import annotations

from typing import TYPE_CHECKING
from app.room import Room
from app.validation_error import ValidationError
from app.not_found_error import NotFoundError

from app.room_repository import RoomRepository


class RoomService:  # trace: CLS-020
    """Owns the room field rules, the case-insensitive name uniqueness and the deactivate/reactivate behaviour."""

    def __init__(self, room_repository: RoomRepository | None = None) -> None:
        self.room_repository = room_repository if room_repository is not None else RoomRepository()

    def list_rooms(self) -> list[Room]:  # trace: OP-063
        """list_rooms."""
        return self.room_repository.find_all()

    def add_room(self, name: str, capacity: str, location: str) -> Room:  # trace: OP-064
        """add_room (rules: BR-008)."""
        self.validate_room_fields(name, capacity, location, None)
        room = Room(
            id=0,
            name=name.strip(),
            capacity=self.parse_capacity(capacity),
            active=True,
            location=location.strip() or None,
        )
        return self.room_repository.save(room)

    def edit_room(self, room_id: int, name: str, capacity: str, location: str) -> Room:  # trace: OP-065
        """edit_room (rules: BR-008)."""
        room = self.room_repository.find_by_id(room_id)
        if room is None:
            raise NotFoundError("Room not found")
        self.validate_room_fields(name, capacity, location, room_id)
        room.name = name.strip()
        room.capacity = self.parse_capacity(capacity)
        room.location = location.strip() or None
        return self.room_repository.update(room)

    def set_active(self, room_id: int, active: bool) -> Room:  # trace: OP-066
        """set_active (rules: BR-009)."""
        room = self.room_repository.find_by_id(room_id)
        if room is None:
            raise NotFoundError("Room not found")
        room.active = active
        return self.room_repository.update(room)

    def validate_room_fields(self, name: str, capacity: str, location: str, room_id: int | None) -> None:  # trace: OP-098
        """validate_room_fields (rules: BR-008)."""
        name = (name or "").strip()
        if not name:
            raise ValidationError("Name is required")
        if len(name) > 50:
            raise ValidationError("Name must be at most 50 characters")
        cap = self.parse_capacity(capacity)
        if cap is None or cap < 1 or cap > 50:
            raise ValidationError("Capacity must be an integer between 1 and 50")
        loc = (location or "").strip()
        if len(loc) > 100:
            raise ValidationError("Location must be at most 100 characters")
        existing = self.room_repository.find_by_name_ci(name)
        if existing is not None and (room_id is None or existing.id != room_id):
            raise ValidationError("Room name already exists")

    def parse_capacity(self, value: str) -> int | None:  # trace: OP-114
        """parse_capacity (rules: BR-008)."""
        try:
            return int(str(value).strip())
        except (ValueError, TypeError):
            return None
