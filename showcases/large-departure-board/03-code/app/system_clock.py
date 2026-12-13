"""SystemClock: The real clock in Europe/Zurich."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING
from app import clock

if TYPE_CHECKING:
    from app.clock_cls_010 import Clock
from app.clock_cls_010 import Clock


class SystemClock(Clock):  # trace: CLS-011
    """The real clock in Europe/Zurich."""

    def now(self) -> datetime:  # trace: OP-013
        """now."""
        return clock.now()
