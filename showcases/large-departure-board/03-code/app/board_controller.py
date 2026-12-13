"""BoardController: HTTP endpoints for the start page, the board page and the board JSON."""

from __future__ import annotations

from typing import TYPE_CHECKING
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
from fastapi.responses import HTMLResponse, JSONResponse
from jinja2 import Environment, FileSystemLoader
from app.unknown_stop_error import UnknownStopError

if TYPE_CHECKING:
    from app.board_service import BoardService
    from app.board_presenter import BoardPresenter
from app.board_service import BoardService


if TYPE_CHECKING:
    from app.board_snapshot import BoardSnapshot
    from app.board_service import BoardService


TEMPLATES_DIR = Path(__file__).parent / "templates"


TZ = ZoneInfo("Europe/Zurich")


def _format_time(dt: datetime) -> str:
    if dt.tzinfo is not None:
        dt = dt.astimezone(TZ)
    return dt.strftime("%H:%M")


ENV = Environment(loader=FileSystemLoader(str(TEMPLATES_DIR)), autoescape=True)


class BoardController:  # trace: CLS-007
    """HTTP endpoints for the start page, the board page and the board JSON."""

    def __init__(self, service: BoardService, presenter: BoardPresenter) -> None:  # trace: OP-025
        self.presenter = presenter  # trace: ATT-028
        self.service = service  # trace: ATT-018

    def show_start_page(self) -> object:  # trace: OP-009
        """show_start_page — route: GET /."""
        return HTMLResponse(self.presenter.render_start_page())

    def show_board(self, stop_id: str) -> object:  # trace: OP-010
        """show_board (rules: BR-001, BR-002, BR-003, BR-004, BR-006, BR-007) — route: GET /board/{stop_id}."""
        try:
            snapshot = self.service.get_board(stop_id)
        except UnknownStopError:
            return HTMLResponse("Unknown stop", status_code=404)
        return HTMLResponse(self.presenter.render_board_page(stop_id, snapshot))

    def board_json(self, stop_id: str) -> object:  # trace: OP-011
        """board_json (rules: BR-001, BR-002, BR-003, BR-004, BR-006, BR-007) — route: GET /api/board/{stop_id}."""
        try:
            snapshot = self.service.get_board(stop_id)
        except UnknownStopError:
            return JSONResponse({"detail": "Unknown stop"}, status_code=404)
        return JSONResponse(self.presenter.to_json(snapshot))
