"""Room: A bookable group study room with its master data and active flag."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING


@dataclass
class Room:  # trace: CLS-001
    """A bookable group study room with its master data and active flag."""

    id: int  # trace: ATT-024
    name: str  # trace: ATT-002
    capacity: int  # trace: ATT-003
    active: bool  # trace: ATT-005
    location: str | None = None  # trace: ATT-004
