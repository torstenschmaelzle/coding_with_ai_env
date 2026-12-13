"""AuthService: Checks credentials, owns the server-side sessions and enforces the role of a request."""

from __future__ import annotations

from typing import TYPE_CHECKING
from app.login_result import LoginResult
from app.unauthenticated_error import UnauthenticatedError
from app.forbidden_error import ForbiddenError
from app.validation_error import ValidationError
from app.role import Role
from app.web.db import hash_password

if TYPE_CHECKING:
    from app.user import User
from app.user_repository import UserRepository
from app.session_store import SessionStore


class AuthService:  # trace: CLS-012
    """Checks credentials, owns the server-side sessions and enforces the role of a request."""

    def __init__(self, user_repository: UserRepository | None = None, session_store: SessionStore | None = None) -> None:
        self.user_repository = user_repository if user_repository is not None else UserRepository()
        self.session_store = session_store if session_store is not None else SessionStore()

    def login(self, username: str, password: str) -> LoginResult:  # trace: OP-045
        """login."""
        user = self.user_repository.find_by_username(username)
        if user is None or user.password_hash != hash_password(password):
            raise ValidationError("Invalid username or password")
        token = self.session_store.create(user)
        return LoginResult(session_token=token, user=user)

    def logout(self, session_token: str) -> None:  # trace: OP-046
        """logout."""
        self.session_store.delete(session_token)

    def current_user(self, session_token: str) -> User | None:  # trace: OP-055
        """current_user."""
        if not session_token:
            return None
        return self.session_store.get(session_token)

    def require_role(self, session_token: str, role: Role) -> User:  # trace: OP-056
        """require_role."""
        user = self.current_user(session_token)
        if user is None:
            raise UnauthenticatedError("Not logged in")
        if user.role != role:
            raise ForbiddenError("Forbidden")
        return user
