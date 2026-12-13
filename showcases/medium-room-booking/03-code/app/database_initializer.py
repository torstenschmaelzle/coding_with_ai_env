"""DatabaseInitializer: Creates the SQLite schema (rooms, bookings, users, sessions) and seeds the student and staff accounts at start-up."""

from __future__ import annotations

from typing import TYPE_CHECKING

from app.user_repository import UserRepository


class DatabaseInitializer:  # trace: CLS-035
    """Creates the SQLite schema (rooms, bookings, users, sessions) and seeds the student and staff accounts at start-up."""

    def __init__(self, user_repository: UserRepository | None = None) -> None:
        self.user_repository = user_repository if user_repository is not None else UserRepository()

    def initialize(self) -> None:  # trace: OP-109
        """initialize."""
        from app.web.db import init_db

        init_db()

    def create_schema(self) -> None:  # trace: OP-117
        """create_schema."""
        from app.web.db import init_db

        init_db()
