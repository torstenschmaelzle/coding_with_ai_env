"""SessionStore: Maps an opaque session token to the logged-in user; the token travels with each request."""

from __future__ import annotations

from typing import TYPE_CHECKING
import secrets

if TYPE_CHECKING:
    from app.user import User


class SessionStore:  # trace: CLS-022
    """Maps an opaque session token to the logged-in user; the token travels with each request."""

    def create(self, user: User) -> str:  # trace: OP-078
        """create."""
        token = secrets.token_urlsafe(24)
        self._sessions[token] = user
        return token

    def get(self, session_token: str) -> User | None:  # trace: OP-079
        """get."""
        return self._sessions.get(session_token)

    def delete(self, session_token: str) -> None:  # trace: OP-080
        """delete."""
        self._sessions.pop(session_token, None)

    def __init__(self) -> None:
        self._sessions: dict[str, User] = {}
