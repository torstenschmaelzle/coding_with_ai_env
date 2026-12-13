"""GameController: Serves the page and handles the two form posts; renders the board, the status line, the message and the score line."""

from __future__ import annotations

from typing import TYPE_CHECKING
from pathlib import Path
from fastapi.templating import Jinja2Templates
from app.game_status import GameStatus
from app.move_error import MoveError

from app.game_service import GameService


if TYPE_CHECKING:
    from app.game import Game


STATUS_TEXT = {
    GameStatus.X_TURN: "X's turn",
    GameStatus.O_TURN: "O's turn",
    GameStatus.X_WINS: "X wins",
    GameStatus.O_WINS: "O wins",
    GameStatus.DRAW: "Draw",
}


class GameController:  # trace: CLS-005
    """Serves the page and handles the two form posts; renders the board, the status line, the message and the score line."""

    def __init__(self, service: GameService | None = None) -> None:
        self.service = service if service is not None else GameService.get_instance()  # trace: ATT-008
        self._templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))

    def show_board(self) -> str:  # trace: OP-012
        """show_board — route: GET /."""
        return self._render(self.service.get_game(), "")

    def play_move(self, cell_index: str) -> str:  # trace: OP-013
        """play_move (rules: BR-001, BR-002, BR-003, BR-004, BR-005, BR-007) — route: POST /move."""
        try:
            game = self.service.play_move(cell_index)
        except MoveError as exc:
            message = exc.message if exc.message else "Invalid cell"
            return self._render(self.service.get_game(), message)
        return self._render(game, "")

    def new_game(self) -> str:  # trace: OP-014
        """new_game (rules: BR-006) — route: POST /new-game."""
        return self._render(self.service.new_game(), "")

    def _render(self, game: Game, message: str) -> str:
        status = game.status if isinstance(game.status, GameStatus) else GameStatus(game.status)
        template = self._templates.get_template("board.html")
        return template.render(
            cells=game.board,
            status=STATUS_TEXT.get(status, "X's turn"),
            score=self.service.get_score().summary(),
            message=message,
        )
