"""DepartureDTO: JSON shape of one departure row with the snake_case keys and the Zurich display times required by REQ-006."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING


@dataclass
class DepartureDTO:  # trace: CLS-022
    """JSON shape of one departure row with the snake_case keys and the Zurich display times required by REQ-006."""

    line: str  # trace: ATT-055
    destination: str  # trace: ATT-056
    scheduled_display: str  # trace: ATT-057
    expected_display: str  # trace: ATT-058
    delay_minutes: int  # trace: ATT-059
    platform: str  # trace: ATT-060
    category: str  # trace: ATT-061
    countdown_minutes: int  # trace: ATT-062
