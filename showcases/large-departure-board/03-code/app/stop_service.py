"""StopService: Orchestrates one board request: resolves the stop, honours the 30 s cache, fetches and persists departures, marks the board stale on failure and delegates selection to DepartureSelector."""

from __future__ import annotations

from typing import TYPE_CHECKING
from datetime import datetime, timezone
from app.system_clock import SystemClock
from app.board import Board
from app.transport_error import TransportError
from app.departure import Departure

if TYPE_CHECKING:
    from app.transport_client import TransportClient
    from app.board import Board
    from app.departure_repository import DepartureRepository
    from app.clock_cls_016 import Clock
    from app.stop_catalog import StopCatalog
    from app.departure_selector import DepartureSelector
from app.transport_client import TransportClient
from app.departure_repository import DepartureRepository
from app.stop_catalog import StopCatalog
from app.departure_selector import DepartureSelector


if TYPE_CHECKING:
    from app.transport_client import TransportClient
    from app.board import Board
    from app.departure_repository import DepartureRepository
    from app.clock_cls_016 import Clock
    from app.stop_catalog import StopCatalog
    from app.departure_selector import DepartureSelector
    from app.departure import Departure


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


class StopService:  # trace: CLS-012
    """Orchestrates one board request: resolves the stop, honours the 30 s cache, fetches and persists departures, marks the board stale on failure and delegates selection to DepartureSelector."""

    def __init__(self, clock: Clock | None = None, cache: list[Board] | None = None, transport_client: TransportClient | None = None, repository: DepartureRepository | None = None, catalog: StopCatalog | None = None, selector: DepartureSelector | None = None) -> None:
        self.clock = clock if clock is not None else SystemClock()  # trace: ATT-041
        self.cache = cache if cache is not None else []  # trace: ATT-042
        self.transport_client = transport_client if transport_client is not None else TransportClient()  # trace: ATT-039
        self.repository = repository if repository is not None else DepartureRepository()  # trace: ATT-040
        self.catalog = catalog if catalog is not None else StopCatalog()  # trace: ATT-048
        self.selector = selector if selector is not None else DepartureSelector()  # trace: ATT-049

    def get_board(self, stop_id: str) -> Board | None:  # trace: OP-020
        """get_board (rules: BR-001, BR-003, BR-004)."""
        stop = self.catalog.find(stop_id)
        if stop is None:
            return None
        now = self.clock.now()
        cached = self._find_cached(stop_id)
        if cached is not None and not cached.stale:
            age = (_as_utc(now) - _as_utc(cached.last_updated)).total_seconds()
            if age < 30:
                deps = self._with_countdown(cached.departures, now)
                return Board(stop, cached.last_updated, False, deps, None)
        try:
            raw = self.transport_client.fetch_departures(stop_id)
            selected = self.selector.select_next_departures(raw, now)
            selected = self._with_countdown(selected, now)
            self.repository.save(stop_id, selected)
            board = Board(stop, now, False, selected, None)
            self._update_cache(board)
            return board
        except TransportError:
            if self.repository._has_cache(stop_id):
                cached_deps = self.repository.load(stop_id)
                selected = self.selector.select_next_departures(cached_deps, now)
                selected = self._with_countdown(selected, now)
                return Board(stop, now, True, selected, "Transport API unavailable")
            return Board(stop, now, True, [], "Transport API unavailable")

    def _find_cached(self, stop_id: str) -> Board | None:
        for b in self.cache:
            if b.stop.id == stop_id:
                return b
        return None

    def _update_cache(self, board: Board) -> None:
        self.cache[:] = [b for b in self.cache if b.stop.id != board.stop.id]
        self.cache.append(board)

    def _with_countdown(self, departures: list[Departure], now: datetime) -> list[Departure]:
        result = []
        for d in departures:
            countdown = int((_as_utc(d.expected_time) - _as_utc(now)).total_seconds() // 60)
            result.append(Departure(
                line=d.line,
                destination=d.destination,
                expected_time=d.expected_time,
                scheduled_time=d.scheduled_time,
                delay_minutes=d.delay_minutes,
                platform=d.platform,
                category=d.category,
                countdown_minutes=countdown,
            ))
        return result
