"""User: Common login data of a student or a staff member."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.role import Role


class User:  # trace: CLS-003
    """Common login data of a student or a staff member."""

    def __init__(self, username: str | None = None, password_hash: str | None = None, role: Role | None = None) -> None:
        self.username = username  # trace: ATT-012
        self.password_hash = password_hash  # trace: ATT-020
        self.role = role  # trace: ATT-014
