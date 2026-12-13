"""Clock: The single injectable source of 'now' for every rule."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING
from app import clock as _clock


class Clock:  # trace: CLS-009
    """The single injectable source of 'now' for every rule."""

    def now(self) -> datetime:  # trace: OP-043
        """now (rules: BR-003, BR-004)."""
        return _clock.now()
