"""BookingService: Owns every booking rule: slot grid, opening hours, booking window, room and student overlaps, daily limit and both cancellation cutoffs; reads the current time only from the injected clock."""

from __future__ import annotations

from datetime import date, time
from typing import TYPE_CHECKING
from datetime import date, time, datetime, timedelta
from app.room import Room
from app.booking import Booking
from app.booking_status import BookingStatus
from app.validation_error import ValidationError
from app.not_found_error import NotFoundError
from app.system_clock import SystemClock

if TYPE_CHECKING:
    from app.clock_cls_023 import Clock
from app.room_repository import RoomRepository
from app.booking_repository import BookingRepository


def _booking_end(date: date, start_time: time, duration_minutes: int) -> datetime:
    return datetime.combine(date, start_time) + timedelta(minutes=duration_minutes)


class BookingService:  # trace: CLS-019
    """Owns every booking rule: slot grid, opening hours, booking window, room and student overlaps, daily limit and both cancellation cutoffs; reads the current time only from the injected clock."""

    def __init__(self, clock: Clock | None = None, room_repository: RoomRepository | None = None, booking_repository: BookingRepository | None = None) -> None:
        self.clock = clock if clock is not None else SystemClock()  # trace: ATT-038
        self.room_repository = room_repository if room_repository is not None else RoomRepository()
        self.booking_repository = booking_repository if booking_repository is not None else BookingRepository()

    def search_free_rooms(self, date: str, start_time: str, duration: str) -> list[Room]:  # trace: OP-057
        """search_free_rooms (rules: BR-002, BR-004, BR-009)."""
        d, t, dur = self._parse(date, start_time, duration)
        if dur not in (30, 60, 90, 120):
            raise ValidationError("Duration must be a multiple of 30 between 30 and 120 minutes")
        if t.minute % 30 != 0 or t.second != 0:
            raise ValidationError("Start and end must be on 30-minute slot boundaries")
        end_dt = _booking_end(d, t, dur)
        end_time = end_dt.time()
        if end_time.minute % 30 != 0 or end_time.second != 0:
            raise ValidationError("Start and end must be on 30-minute slot boundaries")
        if end_dt.date() != d or not self.is_within_opening_hours(d, t, end_time):
            if d.weekday() >= 5:
                raise ValidationError("At the weekend rooms can only be booked between 10:00 and 16:00.")
            raise ValidationError("Bookings must lie between 08:00 and 20:00")
        rooms = self.room_repository.find_active_ordered_by_name()
        free = []
        for room in rooms:
            if not self.booking_repository.find_active_overlapping(room.id, d, t, end_time):
                free.append(room)
        return free

    def create_booking(self, student_username: str, room_name: str, date: str, start_time: str, duration: str) -> Booking:  # trace: OP-058
        """create_booking (rules: BR-001, BR-002, BR-003, BR-004, BR-005, BR-009, BR-011)."""
        d, t, dur = self._parse(date, start_time, duration)
        self.validate_slot(d, t, dur)
        room = self.room_repository.find_by_name_ci(room_name)
        if room is None:
            raise ValidationError("Room not found")
        if not room.active:
            raise ValidationError("Room is not available")
        end_dt = _booking_end(d, t, dur)
        end_time = end_dt.time()
        if self.booking_repository.find_active_overlapping(room.id, d, t, end_time):
            raise ValidationError("This room is already booked for the selected time")
        student_bookings = self.booking_repository.find_active_by_student(student_username)
        for b in student_bookings:
            if b.date == d and b.start_time < end_time and b.end_time > t:
                raise ValidationError("You already have a booking that overlaps this time")
        same_day = [b for b in student_bookings if b.date == d]
        if len(same_day) >= 2:
            raise ValidationError("You already have 2 active bookings on this day")
        booking = self.build_booking(student_username, room.id, d, t, dur)
        return self.booking_repository.save(booking)

    def list_my_bookings(self, student_username: str) -> list[Booking]:  # trace: OP-059
        """list_my_bookings (rules: BR-011)."""
        now = self.clock.now()
        bookings = self.booking_repository.find_active_by_student(student_username)
        future = [b for b in bookings if datetime.combine(b.date, b.end_time) > now]
        return sorted(future, key=lambda b: (b.date, b.start_time))

    def cancel_booking(self, student_username: str, booking_id: int) -> None:  # trace: OP-060
        """cancel_booking (rules: BR-006, BR-010, BR-011)."""
        booking = self.booking_repository.find_by_id(booking_id)
        if booking is None or booking.student_username != student_username:
            raise NotFoundError("Booking not found")
        if booking.status != BookingStatus.ACTIVE:
            raise ValidationError("Booking is not active")
        start_dt = datetime.combine(booking.date, booking.start_time)
        if self.clock.now() > start_dt - timedelta(hours=2):
            raise ValidationError("Cancellation is only possible at least 2 hours before the start")
        booking.status = BookingStatus.CANCELLED
        self.booking_repository.update(booking)

    def list_staff_bookings(self) -> list[Booking]:  # trace: OP-061
        """list_staff_bookings (rules: BR-011)."""
        now = self.clock.now()
        bookings = self.booking_repository.find_future_bookings(now)
        return sorted(bookings, key=lambda b: (b.date, b.start_time))

    def staff_cancel_booking(self, booking_id: int) -> None:  # trace: OP-062
        """staff_cancel_booking (rules: BR-007, BR-010, BR-011)."""
        booking = self.booking_repository.find_by_id(booking_id)
        if booking is None:
            raise NotFoundError("Booking not found")
        start_dt = datetime.combine(booking.date, booking.start_time)
        if start_dt <= self.clock.now():
            raise ValidationError("The booking has already started")
        booking.status = BookingStatus.CANCELLED
        self.booking_repository.update(booking)

    def parse_slot(self, date: str, start_time: str, duration: str) -> Booking:  # trace: OP-113
        """parse_slot (rules: BR-002)."""
        d, t, dur = self._parse(date, start_time, duration)
        end_dt = _booking_end(d, t, dur)
        return Booking(
            id=0,
            date=d,
            start_time=t,
            end_time=end_dt.time(),
            status=BookingStatus.ACTIVE,
            student_username="",
            room_id=0,
        )

    def validate_slot(self, date: date, start_time: time, duration_minutes: int) -> None:  # trace: OP-097
        """validate_slot (rules: BR-001, BR-002, BR-003, BR-011)."""
        if duration_minutes > 120:
            raise ValidationError("A booking may last at most 2 hours")
        if duration_minutes % 30 != 0 or duration_minutes < 30:
            raise ValidationError("Duration must be a multiple of 30 between 30 and 120 minutes")
        if start_time.minute % 30 != 0 or start_time.second != 0:
            raise ValidationError("Start and end must be on 30-minute slot boundaries")
        end_dt = _booking_end(date, start_time, duration_minutes)
        end_time = end_dt.time()
        if end_time.minute % 30 != 0 or end_time.second != 0:
            raise ValidationError("Start and end must be on 30-minute slot boundaries")
        if date.weekday() >= 5:
            if start_time < time(10, 0) or end_time > time(16, 0) or end_dt.date() != date:
                raise ValidationError("At the weekend rooms can only be booked between 10:00 and 16:00.")
        else:
            if start_time < time(8, 0) or end_time > time(20, 0) or end_dt.date() != date:
                raise ValidationError("Bookings must lie between 08:00 and 20:00")
        now = self.clock.now()
        if datetime.combine(date, start_time) <= now:
            raise ValidationError("The booking must start in the future")
        if date > now.date() + timedelta(days=14):
            raise ValidationError("Bookings can be made at most 14 days in advance")

    def is_within_opening_hours(self, date: date, start_time: time, end_time: time) -> bool:  # trace: OP-100
        """is_within_opening_hours (rules: BR-002)."""
        if date.weekday() >= 5:
            return start_time >= time(10, 0) and end_time <= time(16, 0)
        return start_time >= time(8, 0) and end_time <= time(20, 0)

    def build_booking(self, student_username: str, room_id: int, date: date, start_time: time, duration_minutes: int) -> Booking:  # trace: OP-102
        """build_booking (rules: BR-001)."""
        end_dt = _booking_end(date, start_time, duration_minutes)
        return Booking(
            id=0,
            date=date,
            start_time=start_time,
            end_time=end_dt.time(),
            status=BookingStatus.ACTIVE,
            student_username=student_username,
            room_id=room_id,
        )

    def _parse(self, date_str: str, start_time_str: str, duration_str: str):
        try:
            d = date.fromisoformat(date_str)
            t = time.fromisoformat(start_time_str)
            dur = int(duration_str)
        except (ValueError, TypeError):
            raise ValidationError("Please enter a valid date, start time and duration")
        return d, t, dur
