"""GameController: Serves the page and handles the two browser actions; renders the board, status line, score line and a transient message."""

from __future__ import annotations

from typing import TYPE_CHECKING
from pathlib import Path
from fastapi.templating import Jinja2Templates
from app.move_error import MoveError

if TYPE_CHECKING:
    from app.game import Game
    from app.score import Score
from app.game_service import GameService


class GameController:  # trace: CLS-005
    """Serves the page and handles the two browser actions; renders the board, status line, score line and a transient message."""

    def __init__(self, game_service: GameService | None = None) -> None:
        self.game_service = game_service if game_service is not None else GameService()
        self._templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))

    def show_board(self) -> str:  # trace: OP-015
        """show_board (rules: BR-012) — route: GET /."""
        return self._render(self.game_service.get_game())

    def play_move(self, cell: str) -> str:  # trace: OP-016
        """play_move (rules: BR-012) — route: POST /move."""
        try:
            game = self.game_service.play_move(cell)
            message = ""
        except MoveError as error:
            game = self.game_service.get_game()
            message = error.message or "Invalid cell"
        return self._render(game, message)

    def new_game(self) -> str:  # trace: OP-017
        """new_game (rules: BR-007) — route: POST /new."""
        return self._render(self.game_service.new_game())

    def render_page(self, game: Game, score: Score, message: str) -> str:  # trace: OP-026
        """render_page (rules: BR-012)."""
        template = self._templates.get_template("index.html")
        return template.render(
            cells=game.cells,
            status=game.status_text(),
            score=score.text(),
            message=message,
        )

    def _render(self, game: 'Game', message: str='') -> str:
        return self.render_page(game, self.game_service.get_score(), message)
