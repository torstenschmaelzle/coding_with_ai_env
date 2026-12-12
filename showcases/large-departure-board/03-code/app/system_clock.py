"""SystemClock: Default Clock implementation returning the real current time; injected when no test clock is given."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING
from datetime import datetime, timezone
from app import clock

if TYPE_CHECKING:
    from app.clock_cls_016 import Clock
from app.clock_cls_016 import Clock


class SystemClock(Clock):  # trace: CLS-020
    """Default Clock implementation returning the real current time; injected when no test clock is given."""

    def now(self) -> datetime:  # trace: OP-033
        """now (rules: BR-006)."""
        dt = clock.now()
        if dt.tzinfo is None:
            return dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
