"""AuthController: Serves the root redirect, the login page, the login submit and the logout submit."""

from __future__ import annotations

from typing import TYPE_CHECKING
from app.controller_result import ControllerResult
from app.validation_error import ValidationError
from app.role import Role
from app.web.templating import render

from app.auth_service import AuthService


class AuthController:  # trace: CLS-024
    """Serves the root redirect, the login page, the login submit and the logout submit."""

    def __init__(self, auth_service: AuthService | None = None) -> None:
        self.auth_service = auth_service if auth_service is not None else AuthService()

    def get_root(self, session_token: str | None) -> ControllerResult:  # trace: OP-082
        """get_root — route: GET /."""
        user = self.auth_service.current_user(session_token or "")
        if user is None:
            return ControllerResult.redirect("/login", None, False)
        if user.role == Role.STUDENT:
            return ControllerResult.redirect("/search", None, False)
        return ControllerResult.redirect("/staff/rooms", None, False)

    def get_login(self) -> ControllerResult:  # trace: OP-083
        """get_login — route: GET /login."""
        return ControllerResult.page(render("login.html", error="", username=""), 200)

    def post_login(self, username: str, password: str) -> ControllerResult:  # trace: OP-084
        """post_login — route: POST /login."""
        try:
            result = self.auth_service.login(username, password)
        except ValidationError as exc:
            return ControllerResult.page(render("login.html", error=exc.message, username=username), 200)
        url = "/search" if result.user.role == Role.STUDENT else "/staff/rooms"
        return ControllerResult.redirect(url, result.session_token, False)

    def post_logout(self, session_token: str) -> ControllerResult:  # trace: OP-085
        """post_logout — route: POST /logout."""
        self.auth_service.logout(session_token)
        return ControllerResult.redirect("/login", None, True)
