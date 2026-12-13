"""Departure: One departure row of a board."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING


@dataclass
class Departure:  # trace: CLS-002
    """One departure row of a board."""

    line: str  # trace: ATT-003
    destination: str  # trace: ATT-004
    scheduled_time: datetime  # trace: ATT-005
    countdown_minutes: int  # trace: ATT-006
    platform: str | None = None  # trace: ATT-024
