"""DepartureSelector: Applies the next-departure rule: drop past departures, sort by expected time, keep at most ten."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING
from datetime import datetime, timezone

if TYPE_CHECKING:
    from app.departure import Departure


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


class DepartureSelector:  # trace: CLS-019
    """Applies the next-departure rule: drop past departures, sort by expected time, keep at most ten."""

    def select_next_departures(self, departures: list[Departure], now: datetime) -> list[Departure]:  # trace: OP-032
        """select_next_departures (rules: BR-002, BR-005)."""
        now_utc = _as_utc(now)
        future = [d for d in departures if _as_utc(d.expected_time) >= now_utc]
        future.sort(key=lambda d: _as_utc(d.expected_time))
        return future[:10]
