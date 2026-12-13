"""UserRepository: Stores the seeded accounts and looks them up by username."""

from __future__ import annotations

from typing import TYPE_CHECKING
from app.user import User
from app.role import Role
from app.web.db import connect


class UserRepository:  # trace: CLS-021
    """Stores the seeded accounts and looks them up by username."""

    def find_by_username(self, username: str) -> User | None:  # trace: OP-077
        """find_by_username."""
        conn = connect()
        row = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
        conn.close()
        if row is None:
            return None
        return User(
            username=row["username"],
            password_hash=row["password_hash"],
            role=Role(row["role"]),
        )

    def create(self, user: User) -> User:  # trace: OP-108
        """create."""
        conn = connect()
        conn.execute(
            "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
            (user.username, user.password_hash, user.role.value),
        )
        conn.commit()
        conn.close()
        return user
