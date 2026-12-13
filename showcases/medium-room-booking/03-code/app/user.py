"""User: A seeded account with a role; sessions are not persisted."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.role import Role


@dataclass
class User:  # trace: CLS-003
    """A seeded account with a role; sessions are not persisted."""

    id: int  # trace: ATT-012
    username: str  # trace: ATT-013
    password: str  # trace: ATT-014
    role: Role  # trace: ATT-015
