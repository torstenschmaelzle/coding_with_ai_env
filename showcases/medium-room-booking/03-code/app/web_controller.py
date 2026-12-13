"""WebController: Serves the pages and routes; resolves the session cookie, checks the role and renders the AppError messages with their status code."""

from __future__ import annotations

from typing import TYPE_CHECKING
from datetime import datetime, timedelta
from app.study_room_service import StudyRoomService, OPEN_START, OPEN_END, BOOKING_WINDOW_DAYS
from datetime import datetime
from pathlib import Path
from jinja2 import Environment, FileSystemLoader
from app.app_error import AppError
from app.booking_status import BookingStatus
from app.role import Role

if TYPE_CHECKING:
    from app.user import User
    from app.redirect import Redirect
from app.study_room_service import StudyRoomService
from app.session_store import SessionStore


_TEMPLATES = Environment(
    loader=FileSystemLoader(str(Path(__file__).parent / "templates")),
    autoescape=True,
)


DURATIONS = (30, 60, 90, 120)


def _render(name: str, **context) -> str:
    return _TEMPLATES.get_template(name).render(**context)


class WebController:  # trace: CLS-006
    """Serves the pages and routes; resolves the session cookie, checks the role and renders the AppError messages with their status code."""

    def __init__(self, service: StudyRoomService | None = None, sessions: SessionStore | None = None) -> None:
        self.service = service if service is not None else StudyRoomService()  # trace: ATT-019
        self.sessions = sessions if sessions is not None else SessionStore()  # trace: ATT-020

    def show_login(self) -> str:  # trace: OP-026
        """show_login — route: GET /login."""
        return self._page(_render("login.html", username="", error="", user=None))

    def login(self, username: str, password: str) -> Redirect:  # trace: OP-027
        """login — route: POST /login."""
        user = self.service.login(username, password)
        if user is None:
            return self._page(
                _render("login.html", username=username, error="Invalid username or password", user=None),
                400,
            )
        token = self.sessions.create_session(user.id)
        target = "/staff/bookings" if user.role == Role.STAFF else "/availability"
        return self._cookie_redirect(token, target)

    def show_availability(self, session_token: str, date: str | None, start: str | None) -> str:  # trace: OP-028
        """show_availability (rules: BR-002, BR-007) — route: GET /availability."""
        try:
            user = self.require_role(session_token, Role.STUDENT)
        except AppError as error:
            if error.status_code == 303:
                return self._login_redirect()
            return self._forbidden(session_token)
        rooms: list[dict] = []
        message = ""
        status = 200
        if date and start:
            try:
                day = datetime.strptime(date, "%Y-%m-%d").date()
            except ValueError:
                message = "Enter a valid date and start time"
                status = 400
            else:
                try:
                    self.service.check_availability_slot(day, start)
                except AppError as error:
                    message = " ".join(error.messages or [])
                    status = 400
                else:
                    start_time = datetime.strptime(start, "%H:%M").time()
                    start_dt = datetime.combine(day, start_time)
                    for room in self.service.list_active_rooms():
                        rooms.append({"room": room, "free": self.service.is_room_free(room.id, start_dt, 30)})
        return self._page(
            _render("availability.html", user=user, date=date, start=start, rooms=rooms, error=message),
            status,
        )

    def show_booking_form(self, session_token: str, room_id: int, date: str, start: str) -> object:  # trace: OP-029
        """show_booking_form (rules: BR-007, BR-005) — route: GET /availability/{room_id}/book."""
        try:
            user = self.require_role(session_token, Role.STUDENT)
        except AppError as error:
            if error.status_code == 303:
                return self._login_redirect()
            return self._forbidden(session_token)
        room = self.service.repository.get_room(room_id)
        if room is None or not room.active:
            return self._page(
                _render("error.html", message="Room is not available", home="/availability", user=user), 400
            )
        try:
            day = datetime.strptime(date, "%Y-%m-%d").date()
            start_time = datetime.strptime(start, "%H:%M").time()
        except ValueError:
            return self._page(
                _render("error.html", message="Room is not available", home="/availability", user=user), 400
            )
        start_dt = datetime.combine(day, start_time)
        try:
            self.service.check_availability_slot(day, start)
            self.service.check_room_bookable(room_id, start_dt)
        except AppError as error:
            return self._page(
                _render("error.html", message=" ".join(error.messages or []), home="/availability", user=user), 400
            )
        return self._page(
            _render(
                "booking_form.html",
                user=user,
                room_name=room.name,
                date=date,
                start=start,
                durations=DURATIONS,
                error="",
            )
        )

    def create_booking(self, session_token: str, room: str, date: str, start: str, duration: int) -> Redirect:  # trace: OP-030
        """create_booking (rules: BR-001, BR-002, BR-004, BR-005, BR-006, BR-007) — route: POST /bookings."""
        try:
            user = self.require_role(session_token, Role.STUDENT)
        except AppError as error:
            if error.status_code == 303:
                return self._login_redirect()
            return self._forbidden(session_token)
        try:
            day = datetime.strptime(date, "%Y-%m-%d").date()
        except ValueError:
            return self._page(
                _render(
                    "booking_form.html",
                    user=user,
                    room_name=room,
                    date=date,
                    start=start,
                    durations=DURATIONS,
                    error="Enter a valid date",
                ),
                400,
            )
        try:
            self.service.create_booking(user.id, room, day, start, duration)
        except AppError as error:
            return self._page(
                _render(
                    "booking_form.html",
                    user=user,
                    room_name=room,
                    date=date,
                    start=start,
                    durations=DURATIONS,
                    error=" ".join(error.messages or []),
                ),
                400,
            )
        return self._redirect("/bookings")

    def show_my_bookings(self, session_token: str) -> str:  # trace: OP-031
        """show_my_bookings (rules: BR-003) — route: GET /bookings."""
        try:
            user = self.require_role(session_token, Role.STUDENT)
        except AppError as error:
            if error.status_code == 303:
                return self._login_redirect()
            return self._forbidden(session_token)
        return self._page(self._my_bookings_html(user))

    def cancel_own_booking(self, session_token: str, booking_id: int) -> Redirect:  # trace: OP-032
        """cancel_own_booking (rules: BR-003) — route: POST /bookings/{booking_id}/cancel."""
        try:
            user = self.require_role(session_token, Role.STUDENT)
        except AppError as error:
            if error.status_code == 303:
                return self._login_redirect()
            return self._forbidden(session_token)
        try:
            self.service.cancel_own_booking(user.id, booking_id)
        except AppError as error:
            if error.status_code == 403:
                return self._forbidden(session_token)
            return self._page(self._my_bookings_html(user, " ".join(error.messages or [])), 400)
        return self._redirect("/bookings")

    def show_staff_rooms(self, session_token: str) -> str:  # trace: OP-033
        """show_staff_rooms — route: GET /staff/rooms."""
        try:
            user = self.require_role(session_token, Role.STAFF)
        except AppError as error:
            if error.status_code == 303:
                return self._login_redirect()
            return self._forbidden(session_token)
        return self._page(self._staff_rooms_html(user))

    def add_room(self, session_token: str, name: str, capacity: int, location: str | None) -> object:  # trace: OP-034
        """add_room — route: POST /staff/rooms."""
        try:
            user = self.require_role(session_token, Role.STAFF)
        except AppError as error:
            if error.status_code == 303:
                return self._login_redirect()
            return self._forbidden(session_token)
        try:
            self.service.add_room(name, capacity, location)
        except AppError as error:
            return self._page(
                self._staff_rooms_html(user, " ".join(error.messages or []), name, capacity, location), 400
            )
        return self._redirect("/staff/rooms")

    def show_edit_room_form(self, session_token: str, room_id: int) -> str:  # trace: OP-051
        """show_edit_room_form — route: GET /staff/rooms/{room_id}/edit."""
        try:
            user = self.require_role(session_token, Role.STAFF)
        except AppError as error:
            if error.status_code == 303:
                return self._login_redirect()
            return self._forbidden(session_token)
        room = self.service.repository.get_room(room_id)
        if room is None:
            return self._page(
                _render("error.html", message="Room not found", home="/staff/rooms", user=user), 404
            )
        return self._page(
            _render(
                "edit_room.html",
                user=user,
                room=room,
                error="",
                form_name=room.name,
                form_capacity=room.capacity,
                form_location=room.location or "",
                form_active=room.active,
            )
        )

    def edit_room(self, session_token: str, room_id: int, name: str, capacity: int, location: str | None, active: bool) -> object:  # trace: OP-035
        """edit_room — route: POST /staff/rooms/{room_id}/edit."""
        try:
            user = self.require_role(session_token, Role.STAFF)
        except AppError as error:
            if error.status_code == 303:
                return self._login_redirect()
            return self._forbidden(session_token)
        try:
            self.service.edit_room(room_id, name, capacity, location, active)
        except AppError as error:
            room = self.service.repository.get_room(room_id)
            if room is None:
                return self._page(
                    _render("error.html", message="Room not found", home="/staff/rooms", user=user), 404
                )
            return self._page(
                _render(
                    "edit_room.html",
                    user=user,
                    room=room,
                    error=" ".join(error.messages or []),
                    form_name=name,
                    form_capacity=capacity,
                    form_location=location,
                    form_active=active,
                ),
                400,
            )
        return self._redirect("/staff/rooms")

    def deactivate_room(self, session_token: str, room_id: int) -> Redirect:  # trace: OP-036
        """deactivate_room (rules: BR-007, BR-008) — route: POST /staff/rooms/{room_id}/deactivate."""
        try:
            user = self.require_role(session_token, Role.STAFF)
        except AppError as error:
            if error.status_code == 303:
                return self._login_redirect()
            return self._forbidden(session_token)
        try:
            self.service.set_room_active(room_id, False)
        except AppError as error:
            return self._page(self._staff_rooms_html(user, " ".join(error.messages or [])), 400)
        return self._redirect("/staff/rooms")

    def activate_room(self, session_token: str, room_id: int) -> Redirect:  # trace: OP-037
        """activate_room (rules: BR-007, BR-008) — route: POST /staff/rooms/{room_id}/activate."""
        try:
            user = self.require_role(session_token, Role.STAFF)
        except AppError as error:
            if error.status_code == 303:
                return self._login_redirect()
            return self._forbidden(session_token)
        try:
            self.service.set_room_active(room_id, True)
        except AppError as error:
            return self._page(self._staff_rooms_html(user, " ".join(error.messages or [])), 400)
        return self._redirect("/staff/rooms")

    def show_staff_bookings(self, session_token: str) -> str:  # trace: OP-038
        """show_staff_bookings — route: GET /staff/bookings."""
        try:
            user = self.require_role(session_token, Role.STAFF)
        except AppError as error:
            if error.status_code == 303:
                return self._login_redirect()
            return self._forbidden(session_token)
        return self._page(self._staff_bookings_html(user))

    def staff_cancel_booking(self, session_token: str, booking_id: int) -> Redirect:  # trace: OP-039
        """staff_cancel_booking (rules: BR-009) — route: POST /staff/bookings/{booking_id}/cancel."""
        try:
            user = self.require_role(session_token, Role.STAFF)
        except AppError as error:
            if error.status_code == 303:
                return self._login_redirect()
            return self._forbidden(session_token)
        try:
            self.service.staff_cancel_booking(booking_id)
        except AppError as error:
            return self._page(self._staff_bookings_html(user, " ".join(error.messages or [])), 400)
        return self._redirect("/staff/bookings")

    def health(self) -> str:  # trace: OP-040
        """health — route: GET /health."""
        return '{"status": "ok"}'

    def require_login(self, session_token: str) -> User:  # trace: OP-059
        """require_login."""
        user_id = self.sessions.user_id_for_token(session_token)
        if user_id is None:
            raise AppError(["Please log in"], 303)
        return self.service.get_user(user_id)

    def require_role(self, session_token: str, role: Role) -> User:  # trace: OP-050
        """require_role (rules: BR-010)."""
        user = self.require_login(session_token)
        if user.role != role:
            raise AppError(["Not allowed"], 403)
        return user

    def render_availability(self, session_token: str, date: str | None, start: str | None, error: str | None) -> str:  # trace: OP-056
        """render_availability."""
        user = self._user_or_none(session_token)
        rooms: list[dict] = []
        if date and start and not error:
            try:
                day = datetime.strptime(date, "%Y-%m-%d").date()
                start_time = datetime.strptime(start, "%H:%M").time()
                start_dt = datetime.combine(day, start_time)
                for room in self.service.list_active_rooms():
                    rooms.append({"room": room, "free": self.service.is_room_free(room.id, start_dt, 30)})
            except ValueError:
                pass
        return _render("availability.html", user=user, date=date, start=start, rooms=rooms, error=error or "")

    def render_staff_rooms(self, session_token: str, messages: list[str]) -> str:  # trace: OP-061
        """render_staff_rooms."""
        user = self._user_or_none(session_token)
        return _render(
            "staff_rooms.html",
            user=user,
            rooms=self.service.list_all_rooms(),
            error=" ".join(messages or []),
            form_name="",
            form_capacity="",
            form_location="",
        )

    def _redirect(self, path: str) -> str:
        return f"__redirect__:{path}"

    def _cookie_redirect(self, token: str, path: str) -> str:
        return f"__cookie__:{token}|{path}"

    def _page(self, html: str, status: int=200) -> str:
        if status == 200:
            return html
        return f"__status__:{status}\n{html}"

    def _user_or_none(self, session_token: str) -> User | None:
        user_id = self.sessions.user_id_for_token(session_token)
        if user_id is None:
            return None
        return self.service.repository.get_user(user_id)

    def _forbidden(self, session_token: str) -> str:
        user = self._user_or_none(session_token)
        home = "/staff/bookings" if user is not None and user.role == Role.STAFF else "/availability"
        return self._page(_render("error.html", message="Not allowed", home=home, user=user), 403)

    def _login_redirect(self) -> str:
        return self._redirect("/login")

    def _my_bookings_html(self, user: User, error: str='') -> str:
        rooms = {room.id: room for room in self.service.list_all_rooms()}
        rows = []
        for booking in self.service.list_my_bookings(user.id):
            rows.append(
                {
                    "booking": booking,
                    "room_name": rooms[booking.room_id].name if booking.room_id in rooms else "?",
                    "date": booking.start.strftime("%Y-%m-%d"),
                    "time": booking.start.strftime("%H:%M") + "-" + booking.end().strftime("%H:%M"),
                    "status": booking.status.value,
                    "can_cancel": self.service.check_own_cancellation(booking.id, user.id),
                }
            )
        return _render("my_bookings.html", user=user, rows=rows, error=error)

    def _staff_rooms_html(self, user: User, error: str='', form_name: str='', form_capacity: object='', form_location: str='') -> str:
        return _render(
            "staff_rooms.html",
            user=user,
            rooms=self.service.list_all_rooms(),
            error=error,
            form_name=form_name,
            form_capacity=form_capacity,
            form_location=form_location,
        )

    def _staff_bookings_html(self, user: User, error: str='') -> str:
        rooms = {room.id: room for room in self.service.list_all_rooms()}
        rows = []
        for booking in self.service.list_staff_bookings():
            owner = self.service.repository.get_user(booking.user_id)
            rows.append(
                {
                    "booking": booking,
                    "room_name": rooms[booking.room_id].name if booking.room_id in rooms else "?",
                    "date": booking.start.strftime("%Y-%m-%d"),
                    "time": booking.start.strftime("%H:%M") + "-" + booking.end().strftime("%H:%M"),
                    "username": owner.username if owner is not None else "?",
                }
            )
        return _render("staff_bookings.html", user=user, rows=rows, error=error)

    def _slot_error(self, start_dt: datetime) -> str:
        if start_dt.minute % 30 != 0 or start_dt.second != 0:
            return "Start time must be on a 30-minute slot"
        if start_dt.time() < OPEN_START:
            return "Booking must start at 08:00 or later"
        end_dt = start_dt + timedelta(minutes=30)
        if end_dt.date() != start_dt.date() or end_dt.time() > OPEN_END:
            return "Booking must end by 20:00"
        now = self.service.clock.now()
        if start_dt < now:
            return "Booking cannot be in the past"
        if start_dt > now + timedelta(days=BOOKING_WINDOW_DAYS):
            return "Bookings can be made at most 14 days ahead"
        return ""
