"""Departure: One departure row: line, destination, scheduled and expected time, delay, platform, category and the server-computed countdown."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING


@dataclass
class Departure:  # trace: CLS-002
    """One departure row: line, destination, scheduled and expected time, delay, platform, category and the server-computed countdown."""

    line: str  # trace: ATT-004
    destination: str  # trace: ATT-047
    expected_time: datetime  # trace: ATT-028
    scheduled_time: datetime  # trace: ATT-033
    delay_minutes: int  # trace: ATT-034
    platform: str  # trace: ATT-035
    category: str  # trace: ATT-036
    countdown_minutes: int  # trace: ATT-037
