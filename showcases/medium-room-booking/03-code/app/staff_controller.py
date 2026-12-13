"""StaffController: Serves the staff pages: room management and the booking list with staff cancellation."""

from __future__ import annotations

from typing import TYPE_CHECKING
from app.controller_result import ControllerResult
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
from app.room_service import RoomService
from app.booking_service import BookingService
from app.auth_service import AuthService


class StaffController:  # trace: CLS-026
    """Serves the staff pages: room management and the booking list with staff cancellation."""

    def __init__(self, room_service: RoomService | None = None, booking_service: BookingService | None = None, auth_service: AuthService | None = None) -> None:
        self.room_service = room_service if room_service is not None else RoomService()
        self.booking_service = booking_service if booking_service is not None else BookingService()
        self.auth_service = auth_service if auth_service is not None else AuthService()

    def get_staff_rooms(self, session_token: str) -> ControllerResult:  # trace: OP-089
        """get_staff_rooms — route: GET /staff/rooms."""
        user = self._check(session_token)
        if isinstance(user, ControllerResult):
            return user
        rooms = self.room_service.list_rooms()
        return ControllerResult.page(
            render(
                "staff_rooms.html",
                user=user,
                rooms=rooms,
                error="",
                form_name="",
                form_capacity="",
                form_location="",
            ),
            200,
        )

    def post_add_room(self, session_token: str, name: str, capacity: str, location: str) -> ControllerResult:  # trace: OP-090
        """post_add_room (rules: BR-008) — route: POST /staff/rooms."""
        user = self._check(session_token)
        if isinstance(user, ControllerResult):
            return user
        try:
            self.room_service.add_room(name, capacity, location)
        except ValidationError as exc:
            rooms = self.room_service.list_rooms()
            return ControllerResult.page(
                render(
                    "staff_rooms.html",
                    user=user,
                    rooms=rooms,
                    error=exc.message,
                    form_name=name,
                    form_capacity=capacity,
                    form_location=location,
                ),
                200,
            )
        return ControllerResult.redirect("/staff/rooms", None, False)

    def post_edit_room(self, session_token: str, room_id: int, name: str, capacity: str, location: str) -> ControllerResult:  # trace: OP-091
        """post_edit_room (rules: BR-008) — route: POST /staff/rooms/{room_id}."""
        user = self._check(session_token)
        if isinstance(user, ControllerResult):
            return user
        try:
            self.room_service.edit_room(room_id, name, capacity, location)
        except (ValidationError, NotFoundError) as exc:
            rooms = self.room_service.list_rooms()
            return ControllerResult.page(
                render(
                    "staff_rooms.html",
                    user=user,
                    rooms=rooms,
                    error=exc.message,
                    form_name="",
                    form_capacity="",
                    form_location="",
                ),
                200,
            )
        return ControllerResult.redirect("/staff/rooms", None, False)

    def post_deactivate_room(self, session_token: str, room_id: int) -> ControllerResult:  # trace: OP-092
        """post_deactivate_room (rules: BR-009) — route: POST /staff/rooms/{room_id}/deactivate."""
        user = self._check(session_token)
        if isinstance(user, ControllerResult):
            return user
        try:
            self.room_service.set_active(room_id, False)
        except NotFoundError as exc:
            rooms = self.room_service.list_rooms()
            return ControllerResult.page(
                render(
                    "staff_rooms.html",
                    user=user,
                    rooms=rooms,
                    error=exc.message,
                    form_name="",
                    form_capacity="",
                    form_location="",
                ),
                200,
            )
        return ControllerResult.redirect("/staff/rooms", None, False)

    def post_reactivate_room(self, session_token: str, room_id: int) -> ControllerResult:  # trace: OP-093
        """post_reactivate_room (rules: BR-009) — route: POST /staff/rooms/{room_id}/reactivate."""
        user = self._check(session_token)
        if isinstance(user, ControllerResult):
            return user
        try:
            self.room_service.set_active(room_id, True)
        except NotFoundError as exc:
            rooms = self.room_service.list_rooms()
            return ControllerResult.page(
                render(
                    "staff_rooms.html",
                    user=user,
                    rooms=rooms,
                    error=exc.message,
                    form_name="",
                    form_capacity="",
                    form_location="",
                ),
                200,
            )
        return ControllerResult.redirect("/staff/rooms", None, False)

    def get_staff_bookings(self, session_token: str) -> ControllerResult:  # trace: OP-094
        """get_staff_bookings (rules: BR-011) — route: GET /staff/bookings."""
        user = self._check(session_token)
        if isinstance(user, ControllerResult):
            return user
        bookings = self.booking_service.list_staff_bookings()
        return ControllerResult.page(
            render("staff_bookings.html", user=user, bookings=self._dtos(bookings), error=""), 200
        )

    def post_staff_cancel(self, session_token: str, booking_id: int) -> ControllerResult:  # trace: OP-095
        """post_staff_cancel (rules: BR-007) — route: POST /staff/bookings/{booking_id}/cancel."""
        user = self._check(session_token)
        if isinstance(user, ControllerResult):
            return user
        try:
            self.booking_service.staff_cancel_booking(booking_id)
        except (ValidationError, NotFoundError) as exc:
            bookings = self.booking_service.list_staff_bookings()
            return ControllerResult.page(
                render("staff_bookings.html", user=user, bookings=self._dtos(bookings), error=exc.message), 200
            )
        return ControllerResult.redirect("/staff/bookings", None, False)

    def to_dto(self, booking: Booking, rooms: list[Room]) -> BookingDTO:  # trace: OP-116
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
            return self.auth_service.require_role(session_token, Role.STAFF)
        except UnauthenticatedError:
            return ControllerResult.redirect("/login", None, False)
        except ForbiddenError:
            return ControllerResult.forbidden()

    def _dtos(self, bookings):
        rooms = self.room_service.list_rooms()
        return [self.to_dto(b, rooms) for b in bookings]
