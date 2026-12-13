"""Clock: The single source of the current time; tests replace it with a fixed clock."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING


class Clock:  # trace: CLS-023
    """The single source of the current time; tests replace it with a fixed clock."""

    def now(self) -> datetime:  # trace: OP-081
        """now (rules: BR-011)."""
        raise NotImplementedError
