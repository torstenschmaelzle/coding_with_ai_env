"""BoardController: Handles the board page and the board JSON endpoint, renders HTML and maps errors to HTTP responses."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING
from pathlib import Path
from urllib.parse import quote
from jinja2 import Environment, FileSystemLoader, select_autoescape
from app.clock_cls_008 import Clock

if TYPE_CHECKING:
    from app.board import Board
from app.board_service import BoardService


_TEMPLATES = Environment(
    loader=FileSystemLoader(str(Path(__file__).parent / "templates")),
    autoescape=select_autoescape(["html"]),
)


class BoardController:  # trace: CLS-006
    """Handles the board page and the board JSON endpoint, renders HTML and maps errors to HTTP responses."""

    def __init__(self, clock: Clock | None = None, service: BoardService | None = None) -> None:
        self.clock = clock if clock is not None else Clock()  # trace: ATT-016
        self.service = service if service is not None else BoardService()  # trace: ATT-015

    def board_page(self, stop: str | None) -> str:  # trace: OP-013
        """board_page (rules: BR-001, BR-002, BR-003, BR-004, BR-011) — route: GET /board."""
        now = self.clock.now()
        board = self.service.get_board(stop, now)
        return self.render_page(board, board.stop.name, now)

    def api_board(self, stop: str | None) -> dict:  # trace: OP-014
        """api_board (rules: BR-001, BR-002, BR-003, BR-004, BR-011) — route: GET /api/board."""
        now = self.clock.now()
        board = self.service.get_board(stop, now)
        return board.to_dict(now, self.clock)

    def render_page(self, board: Board, stop_name: str, now: datetime) -> str:  # trace: OP-021
        """render_page (rules: BR-011)."""
        template = _TEMPLATES.get_template("board.html")
        return template.render(
            board=board,
            stop_name=stop_name,
            stop_encoded=quote(stop_name, safe=""),
            now=now,
            clock=self.clock,
        )
