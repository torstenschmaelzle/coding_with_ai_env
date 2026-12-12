"""BoardController: Serves the board page and the board JSON endpoint; renders HTML or serialises the board to a BoardDTO."""

from __future__ import annotations

from typing import TYPE_CHECKING
from app.board import _format_zurich
from app.web.render import render

if TYPE_CHECKING:
    from app.stop_service import StopService
    from app.board_dto import BoardDTO
from app.stop_service import StopService


class BoardController:  # trace: CLS-006
    """Serves the board page and the board JSON endpoint; renders HTML or serialises the board to a BoardDTO."""

    def __init__(self, stop_service: StopService | None = None) -> None:
        self.stop_service = stop_service if stop_service is not None else StopService()

    def show_board(self, stop_id: str) -> str:  # trace: OP-026
        """show_board (rules: BR-001, BR-005) — route: GET /board."""
        board = self.stop_service.get_board(stop_id)
        if board is None:
            raise ValueError("Unknown stop")
        rows = [
            {
                "line": d.line,
                "destination": d.destination,
                "scheduled": _format_zurich(d.scheduled_time),
                "expected": _format_zurich(d.expected_time),
                "delay": d.delay_minutes,
                "platform": d.platform,
                "category": d.category,
                "countdown": d.countdown_minutes,
            }
            for d in board.departures
        ]
        return render(
            "board.html",
            stop=board.stop,
            stop_id=stop_id,
            rows=rows,
            last_updated=_format_zurich(board.last_updated),
            stale=board.stale,
            error=board.error,
        )

    def show_board_json(self, stop_id: str) -> BoardDTO:  # trace: OP-027
        """show_board_json (rules: BR-001) — route: GET /api/board."""
        board = self.stop_service.get_board(stop_id)
        if board is None:
            raise ValueError("Unknown stop")
        return board.to_dto()
