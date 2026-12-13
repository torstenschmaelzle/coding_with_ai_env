"""SessionStore: In-memory map from a session token to a user id; sessions are not persisted."""

from __future__ import annotations

from typing import TYPE_CHECKING
import secrets


class SessionStore:  # trace: CLS-007
    """In-memory map from a session token to a user id; sessions are not persisted."""

    def __init__(self, sessions: list[int] | None = None) -> None:
        self.sessions = sessions  # trace: ATT-027
        self._sessions: dict[str, int] = {}

    def create_session(self, user_id: int) -> str:  # trace: OP-041
        """create_session."""
        token = secrets.token_urlsafe(24)
        self._sessions[token] = user_id
        return token

    def user_id_for_token(self, token: str) -> int | None:  # trace: OP-042
        """user_id_for_token."""
        if not token:
            return None
        return self._sessions.get(token)
