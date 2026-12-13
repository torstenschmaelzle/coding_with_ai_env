"""Staff: A user with the staff role who manages rooms and bookings."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from app.user import User


@dataclass
class Staff(User):  # trace: CLS-011
    """A user with the staff role who manages rooms and bookings."""

    pass
