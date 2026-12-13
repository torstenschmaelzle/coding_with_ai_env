"""LoginResult: The session token and the user produced by a successful login."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.user import User


@dataclass
class LoginResult:  # trace: CLS-036
    """The session token and the user produced by a successful login."""

    session_token: str  # trace: ATT-048
    user: User  # trace: ATT-049
