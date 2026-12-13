"""BoardService: Owns the board rules: validation, cache lookup, fetching, filtering, sorting, countdowns and stale fallback."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING
from app.data_source_error import DataSourceError
from app.unknown_stop_error import UnknownStopError
from datetime import datetime, timezone
from app.open_data_transport_data_source import OpenDataTransportDataSource
from app.board import Board
from app.board_error import BoardError
from app.stop import Stop
from app.transport_data_source import TransportDataSource

if TYPE_CHECKING:
    from app.departure import Departure
from app.board_cache import BoardCache


MAX_STOP_NAME_LENGTH = 100


CACHE_TTL_SECONDS = 30


FETCH_TIMEOUT_SECONDS = 5.0


MAX_DEPARTURES = 10


def _sort_key(departure: "Departure") -> datetime:
    """Naive UTC timestamp so aware and naive scheduled times sort together."""
    moment = departure.scheduled_time
    if moment.tzinfo is not None:
        moment = moment.astimezone(timezone.utc).replace(tzinfo=None)
    return moment


class BoardService:  # trace: CLS-004
    """Owns the board rules: validation, cache lookup, fetching, filtering, sorting, countdowns and stale fallback."""

    def __init__(self, data_source: TransportDataSource | None = None, board_cache: BoardCache | None = None) -> None:
        self.data_source = data_source if data_source is not None else OpenDataTransportDataSource()  # trace: ATT-013
        self.board_cache = board_cache if board_cache is not None else BoardCache()  # trace: ATT-024

    def get_board(self, stop_name: str | None, now: datetime) -> Board:  # trace: OP-006
        """get_board (rules: BR-001, BR-002, BR-003, BR-004, BR-005, BR-006, BR-007, BR-008, BR-009, BR-010)."""
        name = self.validate_stop_name(stop_name)

        cached = self.board_cache.get(name)
        if cached is not None and cached.is_fresh(now, CACHE_TTL_SECONDS):
            selected = self.select_upcoming_departures(cached.departures, now)
            return self.build_board(cached.stop, selected, cached.last_updated, False)

        try:
            departures = self.data_source.fetch_departures(name, FETCH_TIMEOUT_SECONDS)
        except UnknownStopError:
            # The stop is not known: answer 404, never fall back to stale data (BR-004).
            raise
        except (DataSourceError, Exception):
            # API error or timeout: serve the last successful board for this stop (BR-006, BR-010).
            fallback = cached
            raw = fallback.departures if fallback is not None else []
            selected = self.select_upcoming_departures(raw, now)
            last_updated = fallback.last_updated if fallback is not None else None
            return self.build_board(Stop(name), selected, last_updated, True)

        raw_board = self.build_board(Stop(name), list(departures), now, False)
        self.board_cache.put(name, raw_board)
        selected = self.select_upcoming_departures(raw_board.departures, now)
        return self.build_board(raw_board.stop, selected, raw_board.last_updated, False)

    def validate_stop_name(self, raw_stop_name: str | None) -> str:  # trace: OP-007
        """validate_stop_name (rules: BR-001, BR-002, BR-003)."""
        name = (raw_stop_name or "").strip()
        if not name:
            raise BoardError("Please enter a stop", 400)
        if len(name) > MAX_STOP_NAME_LENGTH:
            raise BoardError("Stop name too long", 400)
        return name

    def select_upcoming_departures(self, departures: list[Departure], now: datetime) -> list[Departure]:  # trace: OP-025
        """select_upcoming_departures (rules: BR-007, BR-008, BR-009)."""
        upcoming = [d for d in (departures or []) if d.is_upcoming(now)]
        upcoming.sort(key=_sort_key)
        return upcoming[:MAX_DEPARTURES]

    def build_board(self, stop: Stop, departures: list[Departure], last_updated: datetime | None, stale: bool) -> Board:  # trace: OP-020
        """build_board."""
        return Board(stop=stop, stale=stale, departures=list(departures), last_updated=last_updated)
