"""SystemClock: The production clock that reads the system time; tests use a fixed clock instead."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING
from app import clock

from app.clock_cls_023 import Clock


class SystemClock(Clock):  # trace: CLS-031
    """The production clock that reads the system time; tests use a fixed clock instead."""

    def now(self) -> datetime:  # trace: OP-099
        """now (rules: BR-011)."""
        return clock.now()
