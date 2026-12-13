"""RoomDTO: View data of one room row on the search and staff pages."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING


@dataclass
class RoomDTO:  # trace: CLS-018
    """View data of one room row on the search and staff pages."""

    id: int  # trace: ATT-037
    name: str  # trace: ATT-021
    capacity: int  # trace: ATT-022
    active: bool  # trace: ATT-028
    location: str | None = None  # trace: ATT-023
