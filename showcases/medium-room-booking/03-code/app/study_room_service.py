"""StudyRoomService: Owns every booking and room rule; reads the current time only from the injected clock."""

from __future__ import annotations

from datetime import date, datetime
from typing import TYPE_CHECKING
from datetime import date, datetime, time as time_cls, timedelta
from app.app_error import AppError
from app.booking import Booking
from app.booking_status import BookingStatus
from app.clock_cls_009 import Clock
from app.room import Room

if TYPE_CHECKING:
    from app.user import User
from app.repository import Repository


DURATIONS = (30, 60, 90, 120)


OPEN_START = time_cls(8, 0)


OPEN_END = time_cls(20, 0)


MAX_NAME = 50


MAX_LOCATION = 100


MIN_CAPACITY = 1


MAX_CAPACITY = 100


BOOKING_WINDOW_DAYS = 14


CANCEL_DEADLINE = timedelta(hours=2)


WEEKEND_START = time_cls(10, 0)


WEEKEND_END = time_cls(16, 0)


WEEKEND_MESSAGE = "At the weekend rooms can only be booked between 10:00 and 16:00"


class StudyRoomService:  # trace: CLS-004
    """Owns every booking and room rule; reads the current time only from the injected clock."""

    def __init__(self, clock: Clock | None = None, repository: Repository | None = None) -> None:
        self.clock = clock if clock is not None else Clock()  # trace: ATT-017
        self.repository = repository if repository is not None else Repository()  # trace: ATT-016

    def bootstrap(self) -> None:  # trace: OP-044
        """bootstrap."""
        self.repository.initialize()

    def login(self, username: str, password: str) -> User | None:  # trace: OP-003
        """login."""
        user = self.repository.find_user_by_username(username)
        if user is None or user.password != password:
            return None
        return user

    def get_user(self, user_id: int) -> User:  # trace: OP-045
        """get_user."""
        user = self.repository.get_user(user_id)
        if user is None:
            raise AppError(["User not found"], 404)
        return user

    def list_active_rooms(self) -> list[Room]:  # trace: OP-004
        """list_active_rooms (rules: BR-007)."""
        return self.repository.list_rooms(True)

    def is_room_free(self, room_id: int, start: datetime, duration_minutes: int) -> bool:  # trace: OP-005
        """is_room_free (rules: BR-005, BR-007)."""
        room = self.repository.get_room(room_id)
        if room is None or not room.active:
            return False
        for booking in self.repository.list_bookings_for_room(room_id, start.date()):
            if booking.status != BookingStatus.CONFIRMED:
                continue
            if booking.overlaps(start, duration_minutes):
                return False
        return True

    def check_availability_slot(self, date: date, start: str) -> None:  # trace: OP-057
        """check_availability_slot (rules: BR-002)."""
        start_time = self._parse_start(start)
        if start_time.minute % 30 != 0 or start_time.second != 0:
            raise AppError(["Start time must be on a 30-minute slot"], 400)
        if self._is_weekend(date):
            if start_time < WEEKEND_START or start_time > time_cls(15, 30):
                raise AppError([WEEKEND_MESSAGE], 400)
        else:
            if start_time < OPEN_START:
                raise AppError(["Booking must start at 08:00 or later"], 400)
            if start_time > time_cls(19, 30):
                raise AppError(["Booking must end by 20:00"], 400)

    def check_booking_slot(self, date: date, start: str, duration_minutes: int) -> None:  # trace: OP-058
        """check_booking_slot (rules: BR-002)."""
        if duration_minutes not in DURATIONS:
            raise AppError(["Duration must be 30, 60, 90 or 120 minutes"], 400)
        start_time = self._parse_start(start)
        if start_time.minute % 30 != 0 or start_time.second != 0:
            raise AppError(["Start time must be on a 30-minute slot"], 400)
        start_dt = datetime.combine(date, start_time)
        end_dt = start_dt + timedelta(minutes=duration_minutes)
        if self._is_weekend(date):
            if start_time < WEEKEND_START or end_dt.date() != date or end_dt.time() > WEEKEND_END:
                raise AppError([WEEKEND_MESSAGE], 400)
        else:
            if start_time < OPEN_START:
                raise AppError(["Booking must start at 08:00 or later"], 400)
            if end_dt.date() != date or end_dt.time() > OPEN_END:
                raise AppError(["Booking must end by 20:00"], 400)

    def check_room_bookable(self, room_id: int, start: datetime) -> None:  # trace: OP-060
        """check_room_bookable (rules: BR-007, BR-005)."""
        room = self.repository.get_room(room_id)
        if room is None or not room.active:
            raise AppError(["Room is not available"], 400)
        for booking in self.repository.list_bookings_for_room(room_id, start.date()):
            if booking.status == BookingStatus.CONFIRMED and booking.overlaps(start, 30):
                raise AppError(["Room is not available"], 400)

    def create_booking(self, user_id: int, room: str, date: date, start: str, duration_minutes: int) -> Booking:  # trace: OP-006
        """create_booking (rules: BR-001, BR-002, BR-004, BR-005, BR-006, BR-007)."""
        if duration_minutes not in DURATIONS:
            raise AppError(["Duration must be 30, 60, 90 or 120 minutes"], 400)
        self.check_booking_slot(date, start, duration_minutes)
        start_time = self._parse_start(start)
        start_dt = datetime.combine(date, start_time)
        now = self.clock.now()
        if start_dt < now:
            raise AppError(["Booking cannot be in the past"], 400)
        if start_dt > now + timedelta(days=BOOKING_WINDOW_DAYS):
            raise AppError(["Bookings can be made at most 14 days ahead"], 400)
        found = self.repository.find_room_by_name(room)
        if found is None or not found.active:
            raise AppError(["Room is not available"], 400)
        for booking in self.repository.list_bookings_for_room(found.id, date):
            if booking.status == BookingStatus.CONFIRMED and booking.overlaps(start_dt, duration_minutes):
                raise AppError(["Room is already booked for this time"], 400)
        for booking in self.repository.list_bookings_for_user(user_id):
            if booking.status == BookingStatus.CONFIRMED and booking.overlaps(start_dt, duration_minutes):
                raise AppError(["You already have a booking at this time"], 400)
        booking = Booking(
            id=0,
            room_id=found.id,
            user_id=user_id,
            start=start_dt,
            duration_minutes=duration_minutes,
            status=BookingStatus.CONFIRMED,
        )
        return self.repository.save_booking(booking)

    def list_my_bookings(self, user_id: int) -> list[Booking]:  # trace: OP-007
        """list_my_bookings."""
        return sorted(self.repository.list_bookings_for_user(user_id), key=lambda b: b.start)

    def check_own_cancellation(self, booking_id: int, user_id: int) -> bool:  # trace: OP-046
        """check_own_cancellation (rules: BR-003)."""
        booking = self.repository.get_booking(booking_id)
        if booking is None or booking.user_id != user_id:
            return False
        if booking.status != BookingStatus.CONFIRMED:
            return False
        return self.clock.now() <= booking.start - CANCEL_DEADLINE

    def cancel_own_booking(self, user_id: int, booking_id: int) -> Booking:  # trace: OP-009
        """cancel_own_booking (rules: BR-003)."""
        booking = self.repository.get_booking(booking_id)
        if booking is None:
            raise AppError(["Booking not found"], 404)
        if booking.user_id != user_id:
            raise AppError(["Not allowed"], 403)
        if booking.status != BookingStatus.CONFIRMED:
            raise AppError(["Booking is already cancelled"], 400)
        if self.clock.now() > booking.start - CANCEL_DEADLINE:
            raise AppError(["Cancellation is only possible up to 2 hours before the start"], 400)
        booking.status = BookingStatus.CANCELLED
        return self.repository.save_booking(booking)

    def list_all_rooms(self) -> list[Room]:  # trace: OP-010
        """list_all_rooms."""
        return self.repository.list_rooms(False)

    def add_room(self, name: str, capacity: int, location: str | None) -> Room:  # trace: OP-011
        """add_room."""
        clean_name, clean_location = self._validate_room(name, capacity, location, None)
        room = Room(
            id=0,
            name=clean_name,
            capacity=capacity,
            active=True,
            location=clean_location or None,
        )
        return self.repository.save_room(room)

    def edit_room(self, room_id: int, name: str, capacity: int, location: str | None, active: bool) -> Room:  # trace: OP-012
        """edit_room."""
        room = self.repository.get_room(room_id)
        if room is None:
            raise AppError(["Room not found"], 404)
        clean_name, clean_location = self._validate_room(name, capacity, location, room_id)
        room.name = clean_name
        room.capacity = capacity
        room.location = clean_location or None
        room.active = bool(active)
        return self.repository.save_room(room)

    def set_room_active(self, room_id: int, active: bool) -> Room:  # trace: OP-013
        """set_room_active (rules: BR-007, BR-008)."""
        room = self.repository.get_room(room_id)
        if room is None:
            raise AppError(["Room not found"], 404)
        room.active = bool(active)
        return self.repository.save_room(room)

    def list_staff_bookings(self) -> list[Booking]:  # trace: OP-014
        """list_staff_bookings."""
        now = self.clock.now()
        rooms = {room.id: room for room in self.repository.list_rooms(False)}
        bookings = [
            b for b in self.repository.list_bookings_ending_after(now)
            if b.status == BookingStatus.CONFIRMED
        ]
        bookings.sort(key=lambda b: (b.start, rooms[b.room_id].name if b.room_id in rooms else ""))
        return bookings

    def staff_cancel_booking(self, booking_id: int) -> Booking:  # trace: OP-015
        """staff_cancel_booking (rules: BR-009)."""
        booking = self.repository.get_booking(booking_id)
        if booking is None:
            raise AppError(["Booking not found"], 404)
        booking.status = BookingStatus.CANCELLED
        return self.repository.save_booking(booking)

    def _validate_room(self, name: str, capacity: int, location: str, room_id: int | None) -> tuple[str, str]:
        messages: list[str] = []
        clean_name = (name or "").strip()
        if not clean_name:
            messages.append("Name is required")
        elif len(clean_name) > MAX_NAME:
            messages.append(f"Name must be at most {MAX_NAME} characters")
        if capacity is None or capacity < MIN_CAPACITY or capacity > MAX_CAPACITY:
            messages.append(f"Capacity must be between {MIN_CAPACITY} and {MAX_CAPACITY}")
        clean_location = (location or "").strip()
        if len(clean_location) > MAX_LOCATION:
            messages.append(f"Location must be at most {MAX_LOCATION} characters")
        if clean_name:
            existing = self.repository.find_room_by_name(clean_name)
            if existing is not None and existing.id != room_id:
                messages.append("Room name already exists")
        if messages:
            raise AppError(messages, 400)
        return clean_name, clean_location

    def _parse_start(self, start: str) -> time_cls:
        try:
            return datetime.strptime(start, "%H:%M").time()
        except (TypeError, ValueError):
            raise AppError(["Start time must be on a 30-minute slot"], 400)

    def _is_weekend(self, day: date) -> bool:
        return day.weekday() >= 5
