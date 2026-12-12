"""BookingService: Owns every business rule: accounts, sessions, room search, booking validation, cancellation and room management."""

from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING
from app.not_logged_in_error import NotLoggedInError
from app.forbidden_error import ForbiddenError
import hashlib
import re
import secrets
from datetime import date, datetime, time, timedelta
from app.clock_cls_010 import Clock
from app.role import Role
from app.room_status import RoomStatus
from app.booking_status import BookingStatus
from app.validation_error import ValidationError

if TYPE_CHECKING:
    from app.account import Account
    from app.room import Room
    from app.booking import Booking
    from app.repository import Repository
    from app.clock_cls_010 import Clock
    from app.role import Role
from app.repository import Repository


def _hash(password: str) -> str:
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


class BookingService:  # trace: CLS-004
    """Owns every business rule: accounts, sessions, room search, booking validation, cancellation and room management."""

    def __init__(self, clock: Clock | None = None, repository: Repository | None = None) -> None:
        self.clock = clock if clock is not None else Clock()  # trace: ATT-025
        self.repository = repository if repository is not None else Repository()  # trace: ATT-017

    def signup(self, username: str, password: str) -> Account:  # trace: OP-001
        """signup (rules: BR-013, BR-014)."""
        self.validate_signup(username, password)
        return self.repository.create_account(username, _hash(password), Role.STUDENT)

    def login(self, username: str, password: str) -> str:  # trace: OP-002
        """login."""
        account = self.repository.find_account_by_username_ci(username)
        if account is None or account.password_hash != _hash(password):
            raise ValidationError("Invalid username or password.")
        token = secrets.token_urlsafe(32)
        self.repository.create_session(token, account.id)
        return token

    def logout(self, session_id: str) -> None:  # trace: OP-003
        """logout."""
        if session_id:
            self.repository.delete_session(session_id)

    def current_user(self, session_id: str) -> Account | None:  # trace: OP-004
        """current_user."""
        if not session_id:
            raise NotLoggedInError("Not logged in.")
        account = self.repository.find_account_by_session(session_id)
        if account is None:
            raise NotLoggedInError("Not logged in.")
        return account

    def seed_staff(self) -> None:  # trace: OP-005
        """seed_staff."""
        if self.repository.find_account_by_username_ci("staff") is None:
            self.repository.create_account("staff", _hash("staff123"), Role.STAFF)

    def search_free_rooms(self, date: date, start: str, duration: int, min_capacity: int) -> list[Room]:  # trace: OP-007
        """search_free_rooms (rules: BR-015)."""
        start_dt = self._parse_start(date, start)
        end_dt = start_dt + timedelta(minutes=duration)
        rooms = self.repository.list_rooms(include_inactive=False)
        result = []
        for room in rooms:
            if room.capacity < min_capacity:
                continue
            bookings = self.repository.list_active_bookings_for_room(room.id)
            if any(b.start < end_dt and b.end > start_dt for b in bookings):
                continue
            result.append(room)
        return result

    def create_booking(self, session_id: str, room_id: int, date: date, start: str, duration: str) -> Booking:  # trace: OP-008
        """create_booking (rules: BR-001, BR-002, BR-003, BR-004, BR-005, BR-006, BR-007, BR-008, BR-011, BR-015)."""
        account = self.current_user(session_id)
        room = self.repository.find_room_by_id(room_id)
        if room is None or room.status != RoomStatus.ACTIVE:
            raise ValidationError("This room is not free for the selected time.")
        try:
            dur = int(str(duration).strip())
        except (TypeError, ValueError):
            raise ValidationError("A booking must last at least 30 minutes.")
        if dur < 30:
            raise ValidationError("A booking must last at least 30 minutes.")
        if dur > 120:
            raise ValidationError("A booking may last at most 2 hours.")
        start_dt = self._parse_start(date, start)
        end_dt = start_dt + timedelta(minutes=dur)
        if start_dt.minute not in (0, 30) or end_dt.minute not in (0, 30):
            raise ValidationError("Bookings must start and end on :00 or :30.")
        now = self.clock.now()
        if start_dt <= now:
            raise ValidationError("The booking must start in the future.")
        if end_dt.date() != start_dt.date() or start_dt.time() < time(8, 0) or end_dt.time() > time(22, 0):
            raise ValidationError("Bookings must be between 08:00 and 22:00.")
        if start_dt.date() > now.date() + timedelta(days=14):
            raise ValidationError("Bookings can be made at most 14 days ahead.")
        account_bookings = self.repository.list_active_bookings_for_account(account.id)
        if any(b.start < end_dt and b.end > start_dt for b in account_bookings):
            raise ValidationError("You already have a booking that overlaps this time.")
        room_bookings = self.repository.list_active_bookings_for_room(room_id)
        if any(b.start < end_dt and b.end > start_dt for b in room_bookings):
            raise ValidationError("This room is not free for the selected time.")
        count = self.repository.count_active_bookings_on_date(account.id, date)
        if count >= 2:
            raise ValidationError("You can have at most 2 active bookings per day.")
        return self.repository.create_booking(account.id, room_id, start_dt, end_dt)

    def list_my_bookings(self, session_id: str) -> list[Booking]:  # trace: OP-009
        """list_my_bookings."""
        account = self.current_user(session_id)
        return self.repository.list_bookings_for_account(account.id)

    def cancel_own_booking(self, session_id: str, booking_id: int) -> Booking:  # trace: OP-010
        """cancel_own_booking (rules: BR-009)."""
        account = self.current_user(session_id)
        booking = self.repository.find_booking_by_id(booking_id)
        if booking is None or booking.account_id != account.id:
            raise ValidationError("Booking not found.")
        if booking.status != BookingStatus.ACTIVE:
            raise ValidationError("Booking is not active.")
        if booking.start - self.clock.now() < timedelta(hours=2):
            raise ValidationError("Bookings can only be cancelled at least 2 hours before the start time.")
        return self.repository.update_booking_status(booking_id, BookingStatus.CANCELLED)

    def list_all_bookings(self, session_id: str) -> list[Booking]:  # trace: OP-011
        """list_all_bookings."""
        self.require_role(session_id, Role.STAFF)
        return self.repository.list_all_bookings()

    def cancel_any_booking(self, session_id: str, booking_id: int) -> Booking:  # trace: OP-012
        """cancel_any_booking (rules: BR-010)."""
        self.require_role(session_id, Role.STAFF)
        booking = self.repository.find_booking_by_id(booking_id)
        if booking is None:
            raise ValidationError("Booking not found.")
        return self.repository.update_booking_status(booking_id, BookingStatus.CANCELLED)

    def list_rooms(self, session_id: str) -> list[Room]:  # trace: OP-013
        """list_rooms."""
        self.require_role(session_id, Role.STAFF)
        return self.repository.list_rooms(include_inactive=True)

    def create_room(self, session_id: str, name: str, capacity: str, location: str, description: str) -> Room:  # trace: OP-014
        """create_room (rules: BR-012)."""
        self.require_role(session_id, Role.STAFF)
        self.validate_room(name, capacity, None)
        cap = int(str(capacity).strip())
        return self.repository.create_room(name.strip(), cap, location, description, RoomStatus.ACTIVE)

    def edit_room(self, session_id: str, room_id: int, name: str, capacity: str, location: str, description: str) -> Room:  # trace: OP-015
        """edit_room (rules: BR-012)."""
        self.require_role(session_id, Role.STAFF)
        room = self.repository.find_room_by_id(room_id)
        if room is None:
            raise ValidationError("Room not found.")
        self.validate_room(name, capacity, room_id)
        cap = int(str(capacity).strip())
        return self.repository.update_room(room_id, name.strip(), cap, location, description, room.status)

    def set_room_active(self, session_id: str, room_id: int, active: bool) -> Room:  # trace: OP-016
        """set_room_active (rules: BR-015)."""
        self.require_role(session_id, Role.STAFF)
        room = self.repository.find_room_by_id(room_id)
        if room is None:
            raise ValidationError("Room not found.")
        status = RoomStatus.ACTIVE if active else RoomStatus.INACTIVE
        return self.repository.update_room(room_id, room.name, room.capacity, room.location, room.description, status)

    def require_role(self, session_id: str, role: Role) -> Account:  # trace: OP-055
        """require_role."""
        account = self.current_user(session_id)
        if account.role != role:
            raise ForbiddenError("Forbidden.")
        return account

    def validate_signup(self, username: str, password: str) -> None:  # trace: OP-056
        """validate_signup (rules: BR-013, BR-014)."""
        if not re.fullmatch(r"[A-Za-z0-9_]{3,30}", username or ""):
            raise ValidationError("Username must be 3 to 30 characters long and contain only letters, digits and underscores.")
        if len(password or "") < 6:
            raise ValidationError("Password must be at least 6 characters long.")
        if self.repository.find_account_by_username_ci(username) is not None:
            raise ValidationError("Username is already taken.")

    def validate_room(self, name: str, capacity: str, room_id: int | None) -> None:  # trace: OP-057
        """validate_room (rules: BR-012)."""
        if not name or not name.strip():
            raise ValidationError("Room name is required.")
        existing = self.repository.find_room_by_name_ci(name.strip())
        if existing is not None and existing.id != room_id:
            raise ValidationError("A room with this name already exists.")
        try:
            cap = int(str(capacity).strip())
        except (TypeError, ValueError):
            raise ValidationError("Capacity must be a positive integer.")
        if cap <= 0:
            raise ValidationError("Capacity must be a positive integer.")

    def create_anonymous_session(self, message: str) -> str:  # trace: OP-073
        """create_anonymous_session."""
        token = secrets.token_urlsafe(32)
        self.repository.create_session(token, None)
        self.set_flash(token, message)
        return token

    def set_flash(self, session_id: str, message: str) -> None:  # trace: OP-068
        """set_flash."""
        if session_id:
            self.repository.set_flash(session_id, message)

    def take_flash(self, session_id: str) -> str | None:  # trace: OP-069
        """take_flash."""
        if not session_id:
            return None
        return self.repository.take_flash(session_id)

    def get_room(self, room_id: int) -> Room:  # trace: OP-074
        """get_room."""
        return self.repository.find_room_by_id(room_id)

    def get_account(self, account_id: int) -> Account:  # trace: OP-075
        """get_account."""
        return self.repository.find_account_by_id(account_id)

    def _parse_start(self, date: date, start: str) -> datetime:
        try:
            h, m = str(start).split(":")
            return datetime.combine(date, time(int(h), int(m)))
        except Exception:
            raise ValidationError("Invalid start time.")
