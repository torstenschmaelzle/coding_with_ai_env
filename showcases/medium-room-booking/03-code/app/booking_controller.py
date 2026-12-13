"""BookingController: Serves the student booking pages: my bookings, book and cancel."""

from __future__ import annotations

from typing import TYPE_CHECKING
from app.controller_result import ControllerResult
from datetime import date as date_cls, time as time_cls
from app.unauthenticated_error import UnauthenticatedError
from app.forbidden_error import ForbiddenError
from app.validation_error import ValidationError
from app.not_found_error import NotFoundError
from app.role import Role
from app.booking_dto import BookingDTO
from app.web.templating import render

if TYPE_CHECKING:
    from app.room import Room
    from app.booking import Booking
from app.booking_service import BookingService
from app.auth_service import AuthService
from app.room_service import RoomService


class BookingController:  # trace: CLS-025
    """Serves the student booking pages: my bookings, book and cancel."""

    def __init__(self, booking_service: BookingService | None = None, auth_service: AuthService | None = None, room_service: RoomService | None = None) -> None:
        self.booking_service = booking_service if booking_service is not None else BookingService()
        self.auth_service = auth_service if auth_service is not None else AuthService()
        self.room_service = room_service if room_service is not None else RoomService()

    def get_my_bookings(self, session_token: str) -> ControllerResult:  # trace: OP-087
        """get_my_bookings — route: GET /my-bookings."""
        user = self._check(session_token)
        if isinstance(user, ControllerResult):
            return user
        bookings = self.booking_service.list_my_bookings(user.username)
        return ControllerResult.page(
            render("my_bookings.html", user=user, bookings=self._dtos(bookings), error=""), 200
        )

    def post_cancel(self, session_token: str, booking_id: int) -> ControllerResult:  # trace: OP-088
        """post_cancel (rules: BR-006) — route: POST /cancel."""
        user = self._check(session_token)
        if isinstance(user, ControllerResult):
            return user
        try:
            self.booking_service.cancel_booking(user.username, booking_id)
        except (ValidationError, NotFoundError) as exc:
            bookings = self.booking_service.list_my_bookings(user.username)
            return ControllerResult.page(
                render("my_bookings.html", user=user, bookings=self._dtos(bookings), error=exc.message), 200
            )
        return ControllerResult.redirect("/my-bookings", None, False)

    def post_book(self, session_token: str, room_name: str, date: str, start_time: str, duration: str) -> ControllerResult:  # trace: OP-103
        """post_book (rules: BR-001, BR-002, BR-003, BR-004, BR-005, BR-009) — route: POST /book."""
        user = self._check(session_token)
        if isinstance(user, ControllerResult):
            return user
        try:
            self.booking_service.create_booking(user.username, room_name, date, start_time, duration)
        except (ValidationError, NotFoundError) as exc:
            return ControllerResult.page(
                render(
                    "search.html",
                    user=user,
                    date=date,
                    start_time=start_time,
                    duration=duration,
                    rooms=[],
                    error=exc.message,
                ),
                200,
            )
        return ControllerResult.redirect("/my-bookings", None, False)

    def to_dto(self, booking: Booking, rooms: list[Room]) -> BookingDTO:  # trace: OP-115
        """to_dto."""
        room = next((r for r in rooms if r.id == booking.room_id), None)
        return BookingDTO(
            id=booking.id,
            student_username=booking.student_username,
            room_name=room.name if room else "?",
            date=booking.date,
            start_time=booking.start_time,
            end_time=booking.end_time,
            status=booking.status,
        )

    def _check(self, session_token: str):
        try:
            return self.auth_service.require_role(session_token, Role.STUDENT)
        except UnauthenticatedError:
            return ControllerResult.redirect("/login", None, False)
        except ForbiddenError:
            return ControllerResult.forbidden()

    def _dtos(self, bookings):
        rooms = self.room_service.list_rooms()
        return [self.to_dto(b, rooms) for b in bookings]
