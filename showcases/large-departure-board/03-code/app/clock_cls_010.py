"""Clock: Supplies the current time so tests can inject a fixed clock."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING


class Clock:  # trace: CLS-010
    """Supplies the current time so tests can inject a fixed clock."""

    def now(self) -> datetime:  # trace: OP-012
        """now."""
        raise NotImplementedError
