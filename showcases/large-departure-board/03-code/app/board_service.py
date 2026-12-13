"""BoardService: Owns the board rules: validation, cache use, filtering, countdown, stale fallback."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo
from datetime import datetime, timedelta
from app.unknown_stop_error import UnknownStopError
from app.transport_error import TransportError
from app.board_snapshot import BoardSnapshot
from app.departure import Departure

if TYPE_CHECKING:
    from app.departure import Departure
    from app.board_snapshot import BoardSnapshot
    from app.transport_client import TransportClient
    from app.board_cache import BoardCache
    from app.clock_cls_010 import Clock
from app.board_cache import BoardCache
from app.transport_client import TransportClient


TZ = ZoneInfo("Europe/Zurich")


WINDOW_MINUTES = 60


MAX_DEPARTURES = 10


def _naive(dt: datetime) -> datetime:
    if dt.tzinfo is not None:
        return dt.astimezone(TZ).replace(tzinfo=None)
    return dt


class BoardService:  # trace: CLS-004
    """Owns the board rules: validation, cache use, filtering, countdown, stale fallback."""

    def __init__(self, cache: BoardCache, client: TransportClient, clock: Clock) -> None:  # trace: OP-024
        self.clock = clock  # trace: ATT-022
        self.cache = cache  # trace: ATT-012
        self.client = client  # trace: ATT-013

    def get_board(self, stop_id: str) -> BoardSnapshot:  # trace: OP-001
        """get_board (rules: BR-004, BR-005, BR-006, BR-007)."""
        if not self.validate_stop_id(stop_id):
            raise UnknownStopError("Unknown stop")
        now = self.clock.now()
        cached = self.cache.get(stop_id, now)
        if cached is not None:
            # Inside the TTL the cached snapshot is served unchanged (AC-012: both responses
            # have the same departures, countdowns included); the countdowns were computed
            # once, at fetch time, by build_response.
            return cached
        try:
            snapshot = self.client.fetch_stationboard(stop_id)
        except TransportError:
            last = self.cache.get_last_success(stop_id)
            if last is not None:
                stale = BoardSnapshot(
                    stop_id=stop_id,
                    station_name=last.station_name,
                    stale=True,
                    fetched_at=last.fetched_at,
                    error=None,
                    departures=list(last.departures),
                )
                return self.build_response(stale, now)
            return BoardSnapshot(
                stop_id=stop_id,
                station_name=None,
                stale=False,
                fetched_at=None,
                error="Departures unavailable",
                departures=[],
            )
        if not snapshot.station_name and not snapshot.departures:
            raise UnknownStopError("Unknown stop")
        selected = self.select_departures(snapshot.departures, now)
        new_snapshot = BoardSnapshot(
            stop_id=stop_id,
            station_name=snapshot.station_name,
            stale=False,
            fetched_at=now,
            error=None,
            departures=selected,
        )
        built = self.build_response(new_snapshot, now)
        self.cache.put(stop_id, built, now)
        return built

    def validate_stop_id(self, stop_id: str) -> bool:  # trace: OP-002
        """validate_stop_id (rules: BR-007)."""
        return bool(stop_id) and stop_id.isdigit()

    def select_departures(self, departures: list[Departure], now: datetime) -> list[Departure]:  # trace: OP-014
        """select_departures (rules: BR-001, BR-002)."""
        now_n = _naive(now)
        window_end = now_n + timedelta(minutes=WINDOW_MINUTES)
        selected = [d for d in departures if now_n <= _naive(d.scheduled_time) <= window_end]
        selected.sort(key=lambda d: _naive(d.scheduled_time))
        return selected[:MAX_DEPARTURES]

    def countdown_minutes(self, scheduled_time: datetime, now: datetime) -> int:  # trace: OP-004
        """countdown_minutes (rules: BR-003)."""
        delta = (_naive(scheduled_time) - _naive(now)).total_seconds()
        return max(0, int(delta // 60))

    def build_response(self, snapshot: BoardSnapshot, now: datetime) -> BoardSnapshot:  # trace: OP-017
        """build_response (rules: BR-001, BR-003)."""
        departures = [
            Departure(
                line=d.line,
                destination=d.destination,
                scheduled_time=d.scheduled_time,
                countdown_minutes=self.countdown_minutes(d.scheduled_time, now),
                platform=d.platform,
            )
            for d in snapshot.departures
        ]
        return BoardSnapshot(
            stop_id=snapshot.stop_id,
            station_name=snapshot.station_name,
            stale=snapshot.stale,
            fetched_at=snapshot.fetched_at,
            error=snapshot.error,
            departures=departures,
        )

    def _recompute_countdowns(self, departures: list[Departure], now: datetime) -> list[Departure]:
        return [
            Departure(
                line=d.line,
                destination=d.destination,
                scheduled_time=d.scheduled_time,
                countdown_minutes=self.countdown_minutes(d.scheduled_time, now),
            )
            for d in departures
        ]
