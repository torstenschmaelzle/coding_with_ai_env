"""Account: A login account with a hashed password and a role."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.role import Role


@dataclass
class Account:  # trace: CLS-001
    """A login account with a hashed password and a role."""

    id: int  # trace: ATT-001
    username: str  # trace: ATT-002
    password_hash: str  # trace: ATT-003
    role: Role  # trace: ATT-004
