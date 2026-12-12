"""Clock: The single Europe/Zurich clock returning the current naive local date-time."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING


class Clock:  # trace: CLS-010
    """The single Europe/Zurich clock returning the current naive local date-time."""

    def now(self) -> datetime:  # trace: OP-062
        """now (rules: BR-005, BR-009)."""
        from app import clock
        return clock.now()
