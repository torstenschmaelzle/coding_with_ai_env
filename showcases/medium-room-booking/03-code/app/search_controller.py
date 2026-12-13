"""SearchController: Renders the student search page and maps the search errors to the page."""

from __future__ import annotations

from typing import TYPE_CHECKING
from app.controller_result import ControllerResult
from app.unauthenticated_error import UnauthenticatedError
from app.forbidden_error import ForbiddenError
from datetime import date as date_cls, time as time_cls
from app.validation_error import ValidationError
from app.role import Role
from app.web.templating import render

from app.booking_service import BookingService
from app.auth_service import AuthService


class SearchController:  # trace: CLS-017
    """Renders the student search page and maps the search errors to the page."""

    def __init__(self, booking_service: BookingService | None = None, auth_service: AuthService | None = None) -> None:
        self.booking_service = booking_service if booking_service is not None else BookingService()
        self.auth_service = auth_service if auth_service is not None else AuthService()

    def get_search(self, session_token: str, date: str | None, start_time: str | None, duration: str | None) -> ControllerResult:  # trace: OP-053
        """get_search (rules: BR-002) — route: GET /search."""
        user = self._check(session_token)
        if isinstance(user, ControllerResult):
            return user
        date = date or ""
        start_time = start_time or ""
        duration = duration or ""
        error = ""
        rooms = []
        if date and start_time and duration:
            try:
                rooms = self.booking_service.search_free_rooms(date, start_time, duration)
            except ValidationError as exc:
                error = exc.message
        return ControllerResult.page(
            render(
                "search.html",
                user=user,
                date=date,
                start_time=start_time,
                duration=duration,
                rooms=rooms,
                error=error,
            ),
            200,
        )

    def _check(self, session_token: str):
        try:
            return self.auth_service.require_role(session_token, Role.STUDENT)
        except UnauthenticatedError:
            return ControllerResult.redirect("/login", None, False)
        except ForbiddenError:
            return ControllerResult.forbidden()
