"""Clock: Injectable source of the current time so tests can freeze now."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING


class Clock:  # trace: CLS-016
    """Injectable source of the current time so tests can freeze now."""

    def now(self) -> datetime:  # trace: OP-025
        """now (rules: BR-006)."""
        raise NotImplementedError
