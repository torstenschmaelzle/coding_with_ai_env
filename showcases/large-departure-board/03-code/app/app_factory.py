"""AppFactory: Wires cache, client, clock, service, presenter and controller for one app instance."""

from __future__ import annotations

from typing import TYPE_CHECKING
from app.board_presenter import BoardPresenter
from app.system_clock import SystemClock

if TYPE_CHECKING:
    from app.board_service import BoardService
    from app.transport_client import TransportClient
    from app.board_cache import BoardCache
    from app.board_controller import BoardController
    from app.clock_cls_010 import Clock
from app.board_cache import BoardCache
from app.transport_client import TransportClient
from app.board_service import BoardService
from app.board_controller import BoardController


class AppFactory:  # trace: CLS-012
    """Wires cache, client, clock, service, presenter and controller for one app instance."""

    def __init__(self, base_url: str | None = None, timeout_seconds: float | None = None, ttl_seconds: float | None = None, board_cache: BoardCache | None = None, transport_client: TransportClient | None = None, board_service: BoardService | None = None, board_controller: BoardController | None = None) -> None:
        self.base_url = base_url  # trace: ATT-025
        self.timeout_seconds = timeout_seconds  # trace: ATT-026
        self.ttl_seconds = ttl_seconds  # trace: ATT-027
        self.board_cache = board_cache if board_cache is not None else BoardCache(ttl_seconds=ttl_seconds)
        self.transport_client = transport_client if transport_client is not None else TransportClient(base_url=base_url, timeout_seconds=timeout_seconds)
        self.board_service = board_service if board_service is not None else BoardService(self.board_cache, self.transport_client, SystemClock())
        self.board_controller = board_controller if board_controller is not None else BoardController(self.board_service, BoardPresenter())

    def create_controller(self, client: TransportClient | None, clock: Clock | None) -> BoardController:  # trace: OP-026
        """create_controller."""
        cache = BoardCache(ttl_seconds=self.ttl_seconds)
        transport = client if client is not None else TransportClient(base_url=self.base_url, timeout_seconds=self.timeout_seconds)
        clock_ = clock if clock is not None else SystemClock()
        service = BoardService(cache, transport, clock_)
        return BoardController(service, BoardPresenter())
