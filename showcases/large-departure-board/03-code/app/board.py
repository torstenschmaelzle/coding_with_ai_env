"""Board: The board of one stop: its stop, the selected departures, the last successful fetch time, the stale flag and an optional error message; converts itself to the JSON DTO."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING
from app.board_dto import BoardDTO
from app.departure_dto import DepartureDTO
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

if TYPE_CHECKING:
    from app.stop import Stop
    from app.departure import Departure
    from app.board_dto import BoardDTO


ZURICH = ZoneInfo("Europe/Zurich")


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _format_zurich(dt: datetime) -> str:
    return _as_utc(dt).astimezone(ZURICH).strftime("%H:%M")


def _to_utc_iso(dt: datetime) -> str:
    return _as_utc(dt).isoformat()


@dataclass
class Board:  # trace: CLS-014
    """The board of one stop: its stop, the selected departures, the last successful fetch time, the stale flag and an optional error message; converts itself to the JSON DTO."""

    stop: Stop  # trace: ATT-029
    last_updated: datetime  # trace: ATT-031
    stale: bool  # trace: ATT-032
    departures: list[Departure] = field(default_factory=list)  # trace: ATT-030
    error: str | None = None  # trace: ATT-038

    def to_dto(self) -> BoardDTO:  # trace: OP-029
        """to_dto (rules: BR-006)."""
        deps = [
            DepartureDTO(
                line=d.line,
                destination=d.destination,
                scheduled_display=_format_zurich(d.scheduled_time),
                expected_display=_format_zurich(d.expected_time),
                delay_minutes=d.delay_minutes,
                platform=d.platform,
                category=d.category,
                countdown_minutes=d.countdown_minutes,
            )
            for d in self.departures
        ]
        return BoardDTO(
            stop=self.stop.id,
            last_updated=_to_utc_iso(self.last_updated),
            stale=self.stale,
            departures=deps,
            error=self.error,
        )
