"""Clock: Injectable clock that provides the current time and formats times in Europe/Zurich."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo
from app import clock as _clock


DEFAULT_ZONE = "Europe/Zurich"


class Clock:  # trace: CLS-008
    """Injectable clock that provides the current time and formats times in Europe/Zurich."""

    def __init__(self, zone: str | None = None) -> None:
        self.zone = zone if zone is not None else DEFAULT_ZONE  # trace: ATT-020

    def now(self) -> datetime:  # trace: OP-016
        """now."""
        moment = _clock.now()
        tz = ZoneInfo(self.zone)
        if moment.tzinfo is None:
            return moment.replace(tzinfo=tz)
        return moment.astimezone(tz)

    def format_time(self, moment: datetime) -> str:  # trace: OP-022
        """format_time (rules: BR-011)."""
        tz = ZoneInfo(self.zone)
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=tz)
        return moment.astimezone(tz).strftime("%H:%M")
