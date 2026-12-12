"""WebController: HTTP pages and form actions; reads the session cookie, calls the service and renders HTML."""

from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING
from app.not_logged_in_error import NotLoggedInError
from app.forbidden_error import ForbiddenError
from app.clock_cls_010 import Clock
from datetime import date, datetime, time, timedelta
from pathlib import Path
from urllib.parse import quote
from jinja2 import Environment, FileSystemLoader, select_autoescape
from app.role import Role
from app.room_status import RoomStatus
from app.booking_status import BookingStatus
from app.validation_error import ValidationError

if TYPE_CHECKING:
    from app.account import Account
    from app.room import Room
    from app.booking_service import BookingService
    from app.clock_cls_010 import Clock
from app.booking_service import BookingService


if TYPE_CHECKING:
    from app.booking_service import BookingService


_env = Environment(loader=FileSystemLoader(str(Path(__file__).parent / "templates")), autoescape=select_autoescape(["html"]))


class WebController:  # trace: CLS-006
    """HTTP pages and form actions; reads the session cookie, calls the service and renders HTML."""

    def __init__(self, clock: Clock | None = None, service: BookingService | None = None) -> None:
        self.clock = clock if clock is not None else Clock()  # trace: ATT-027
        self.service = service if service is not None else BookingService(clock=self.clock)  # trace: ATT-018

    def home(self, session_id: str | None) -> str:  # trace: OP-036
        """home — route: GET /."""
        try:
            account = self.service.current_user(session_id)
        except NotLoggedInError:
            return "REDIRECT:/login"
        if account.role == Role.STAFF:
            return "REDIRECT:/dashboard"
        return "REDIRECT:/search"

    def signup_form(self, session_id: str | None) -> str:  # trace: OP-037
        """signup_form — route: GET /signup."""
        return self._render("signup.html", username="", error="", flash=None)

    def signup(self, username: str, password: str) -> str:  # trace: OP-038
        """signup (rules: BR-013, BR-014) — route: POST /signup."""
        try:
            self.service.signup(username, password)
        except ValidationError as e:
            return self._render("signup.html", error=e.message, username=username, flash=None)
        token = self.service.create_anonymous_session("Account created, please log in.")
        return f"REDIRECT:/login|SETCOOKIE:{token}"

    def login_form(self, session_id: str | None) -> str:  # trace: OP-039
        """login_form — route: GET /login."""
        flash = self.service.take_flash(session_id) if session_id else None
        return self._render("login.html", username="", error="", flash=flash)

    def login(self, username: str, password: str) -> str:  # trace: OP-040
        """login — route: POST /login."""
        try:
            token = self.service.login(username, password)
        except ValidationError as e:
            return self._render("login.html", error=e.message, username=username, flash=None)
        account = self.service.current_user(token)
        target = "/dashboard" if account.role == Role.STAFF else "/search"
        return f"REDIRECT:{target}|SETCOOKIE:{token}"

    def logout(self, session_id: str) -> str:  # trace: OP-041
        """logout — route: POST /logout."""
        if session_id:
            self.service.logout(session_id)
        return "REDIRECT:/login|CLEARCOOKIE"

    def dashboard(self, session_id: str) -> str:  # trace: OP-042
        """dashboard — route: GET /dashboard."""
        try:
            account = self.service.current_user(session_id)
        except NotLoggedInError:
            return "REDIRECT:/login"
        if account.role != Role.STAFF:
            return "REDIRECT:/search"
        return self._render("dashboard.html", user=account)

    def staff_rooms(self, session_id: str) -> str:  # trace: OP-043
        """staff_rooms — route: GET /staff/rooms."""
        try:
            account = self.service.current_user(session_id)
        except NotLoggedInError:
            return "REDIRECT:/login"
        if account.role != Role.STAFF:
            return "FORBIDDEN"
        rooms = self.service.list_rooms(session_id)
        flash = self.service.take_flash(session_id)
        return self._render("staff_rooms.html", user=account, rooms=rooms, error="", form={}, flash=flash)

    def create_room(self, session_id: str, name: str, capacity: str, location: str, description: str) -> str:  # trace: OP-044
        """create_room (rules: BR-012) — route: POST /staff/rooms."""
        try:
            account = self.service.current_user(session_id)
        except NotLoggedInError:
            return "REDIRECT:/login"
        if account.role != Role.STAFF:
            return "FORBIDDEN"
        try:
            self.service.create_room(session_id, name, capacity, location, description)
        except ValidationError as e:
            rooms = self.service.list_rooms(session_id)
            return self._render("staff_rooms.html", user=account, rooms=rooms, error=e.message,
                                form={"name": name, "capacity": capacity, "location": location, "description": description}, flash=None)
        self.service.set_flash(session_id, "Room created.")
        return "REDIRECT:/staff/rooms"

    def edit_room(self, session_id: str, room_id: int, name: str, capacity: str, location: str, description: str) -> str:  # trace: OP-045
        """edit_room (rules: BR-012) — route: POST /staff/rooms/{room_id}/edit."""
        try:
            account = self.service.current_user(session_id)
        except NotLoggedInError:
            return "REDIRECT:/login"
        if account.role != Role.STAFF:
            return "FORBIDDEN"
        try:
            self.service.edit_room(session_id, room_id, name, capacity, location, description)
        except ValidationError as e:
            rooms = self.service.list_rooms(session_id)
            return self._render("staff_rooms.html", user=account, rooms=rooms, error=e.message,
                                form={"name": name, "capacity": capacity, "location": location, "description": description}, flash=None)
        self.service.set_flash(session_id, "Room updated.")
        return "REDIRECT:/staff/rooms"

    def deactivate_room(self, session_id: str, room_id: int) -> str:  # trace: OP-046
        """deactivate_room (rules: BR-015) — route: POST /staff/rooms/{room_id}/deactivate."""
        try:
            account = self.service.current_user(session_id)
        except NotLoggedInError:
            return "REDIRECT:/login"
        if account.role != Role.STAFF:
            return "FORBIDDEN"
        self.service.set_room_active(session_id, room_id, False)
        self.service.set_flash(session_id, "Room deactivated.")
        return "REDIRECT:/staff/rooms"

    def reactivate_room(self, session_id: str, room_id: int) -> str:  # trace: OP-047
        """reactivate_room (rules: BR-015) — route: POST /staff/rooms/{room_id}/reactivate."""
        try:
            account = self.service.current_user(session_id)
        except NotLoggedInError:
            return "REDIRECT:/login"
        if account.role != Role.STAFF:
            return "FORBIDDEN"
        self.service.set_room_active(session_id, room_id, True)
        self.service.set_flash(session_id, "Room reactivated.")
        return "REDIRECT:/staff/rooms"

    def search(self, session_id: str | None, date: date | None, start: str | None, duration: str | None, min_capacity: str | None) -> str:  # trace: OP-048
        """search — route: GET /search."""
        try:
            account = self.service.current_user(session_id)
        except NotLoggedInError:
            return "REDIRECT:/login"
        if date is None:
            date = self.service.clock.now().date()
        start = start or "10:00"
        duration = duration or "60"
        min_capacity = min_capacity or "0"
        rooms = []
        error = ""
        try:
            dur = int(str(duration).strip())
            minc = int(str(min_capacity).strip())
        except (TypeError, ValueError):
            error = "Invalid search values."
        else:
            try:
                rooms = self.service.search_free_rooms(date, start, dur, minc)
            except ValidationError as e:
                error = e.message
        flash = self.service.take_flash(session_id) if session_id else None
        return self._render("search.html", user=account, rooms=rooms, error=error,
                            date=date.isoformat(), start=start, duration=duration, min_capacity=min_capacity, flash=flash)

    def book(self, session_id: str, room_id: int, date: date, start: str, duration: str) -> str:  # trace: OP-049
        """book (rules: BR-001, BR-002, BR-003, BR-004, BR-005, BR-006, BR-007, BR-008, BR-015) — route: POST /book."""
        try:
            account = self.service.current_user(session_id)
        except NotLoggedInError:
            return "REDIRECT:/login"
        try:
            self.service.create_booking(session_id, room_id, date, start, duration)
        except ValidationError as e:
            room = self.service.get_room(room_id)
            return self._booking_page(account, room, date, start, duration, e.message)
        self.service.set_flash(session_id, "Booking confirmed.")
        return "REDIRECT:/my-bookings"

    def my_bookings(self, session_id: str) -> str:  # trace: OP-050
        """my_bookings — route: GET /my-bookings."""
        try:
            account = self.service.current_user(session_id)
        except NotLoggedInError:
            return "REDIRECT:/login"
        account._flash = self.service.take_flash(session_id)
        return self._my_bookings_page(account, "")

    def cancel_booking(self, session_id: str, booking_id: int) -> str:  # trace: OP-051
        """cancel_booking (rules: BR-009) — route: POST /bookings/{booking_id}/cancel."""
        try:
            account = self.service.current_user(session_id)
        except NotLoggedInError:
            return "REDIRECT:/login"
        try:
            self.service.cancel_own_booking(session_id, booking_id)
        except ValidationError as e:
            account._flash = self.service.take_flash(session_id)
            return self._my_bookings_page(account, e.message)
        self.service.set_flash(session_id, "Booking cancelled.")
        return "REDIRECT:/my-bookings"

    def staff_bookings(self, session_id: str) -> str:  # trace: OP-052
        """staff_bookings — route: GET /staff/bookings."""
        try:
            account = self.service.current_user(session_id)
        except NotLoggedInError:
            return "REDIRECT:/login"
        if account.role != Role.STAFF:
            return "FORBIDDEN"
        account._flash = self.service.take_flash(session_id)
        return self._staff_bookings_page(account, "")

    def staff_cancel_booking(self, session_id: str, booking_id: int) -> str:  # trace: OP-053
        """staff_cancel_booking (rules: BR-010) — route: POST /staff/bookings/{booking_id}/cancel."""
        try:
            account = self.service.current_user(session_id)
        except NotLoggedInError:
            return "REDIRECT:/login"
        if account.role != Role.STAFF:
            return "FORBIDDEN"
        try:
            self.service.cancel_any_booking(session_id, booking_id)
        except ValidationError as e:
            account._flash = self.service.take_flash(session_id)
            return self._staff_bookings_page(account, e.message)
        self.service.set_flash(session_id, "Booking cancelled.")
        return "REDIRECT:/staff/bookings"

    def health(self) -> str:  # trace: OP-054
        """health — route: GET /health."""
        return "ok"

    def set_session_cookie(self, session_id: str) -> str:  # trace: OP-060
        """set_session_cookie."""
        return f"SETCOOKIE:{session_id}"

    def clear_session_cookie(self) -> str:  # trace: OP-061
        """clear_session_cookie."""
        return "CLEARCOOKIE"

    def my_bookings_page(self, account: Account, error: str | None, flash: str | None) -> str:  # trace: OP-063
        """_my_bookings_page."""
        account._flash = flash
        return self._my_bookings_page(account, error or "")

    def staff_bookings_page(self, account: Account, error: str | None, flash: str | None) -> str:  # trace: OP-064
        """_staff_bookings_page."""
        account._flash = flash
        return self._staff_bookings_page(account, error or "")

    def booking_page(self, account: Account, room: Room | None, date: date, start: str, duration: str, error: str) -> str:  # trace: OP-076
        """_booking_page."""
        return self._booking_page(account, room, date, start, duration, error)

    def _render(self, name: str, **ctx) -> str:
        return _env.get_template(name).render(**ctx)

    def _my_bookings_page(self, account, error: str='') -> str:
        flash = getattr(account, "_flash", None)
        bookings = self.service.repository.list_bookings_for_account(account.id)
        now = self.service.clock.now()
        upcoming = sorted([b for b in bookings if b.status == BookingStatus.ACTIVE and b.start > now], key=lambda b: b.start)
        past = sorted([b for b in bookings if b.status == BookingStatus.ACTIVE and b.start <= now], key=lambda b: b.start, reverse=True)
        cancelled = sorted([b for b in bookings if b.status == BookingStatus.CANCELLED], key=lambda b: b.start, reverse=True)
        rooms = {r.id: r for r in self.service.repository.list_rooms(include_inactive=True)}
        return self._render("my_bookings.html", user=account, upcoming=upcoming, past=past, cancelled=cancelled, rooms=rooms, error=error, flash=flash)

    def _staff_bookings_page(self, account, error: str='') -> str:
        flash = getattr(account, "_flash", None)
        bookings = self.service.repository.list_all_bookings()
        rooms = {r.id: r for r in self.service.repository.list_rooms(include_inactive=True)}
        accounts = {}
        for b in bookings:
            if b.account_id not in accounts:
                a = self.service.repository.find_account_by_id(b.account_id)
                accounts[b.account_id] = a.username if a else "?"
        return self._render("staff_bookings.html", user=account, bookings=bookings, rooms=rooms, accounts=accounts, error=error, flash=flash)

    def _booking_page(self, account, room, date, start, duration, error: str) -> str:
        return self._render("booking.html", user=account, room=room, date=date.isoformat() if date else "", start=start, duration=duration, error=error, flash=None)
