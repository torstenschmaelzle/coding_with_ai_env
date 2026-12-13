"""GameService: Owns the rules: validates the move, drives the game, keeps the score and stores the single game."""

from __future__ import annotations

from typing import TYPE_CHECKING
from app.score import Score
from app.game_status import GameStatus
from app.move_error import MoveError

if TYPE_CHECKING:
    from app.game import Game
from app.game_store import GameStore


FINISHED = (GameStatus.X_WINS, GameStatus.O_WINS, GameStatus.DRAW)


BOARD_SIZE = 9


class GameService:  # trace: CLS-003
    """Owns the rules: validates the move, drives the game, keeps the score and stores the single game."""
    _instance: "GameService | None" = None
    _shared_score: "Score | None" = None

    def __init__(self, score: Score | None = None, repository: GameStore | None = None) -> None:
        self.score = score if score is not None else Score()  # trace: ATT-010
        self.repository = repository if repository is not None else GameStore()  # trace: ATT-006
        GameService._instance = self

    def get_game(self) -> Game:  # trace: OP-006
        """get_game."""
        return self.repository.get()

    def get_score(self) -> Score:  # trace: OP-017
        """get_score (rules: BR-007)."""
        return self.score

    def play_move(self, cell_index: str) -> Game:  # trace: OP-007
        """play_move (rules: BR-001, BR-002, BR-003, BR-004, BR-005, BR-007)."""
        game = self.repository.get()
        status = game.status if isinstance(game.status, GameStatus) else GameStatus(game.status)
        if status in FINISHED:
            raise MoveError("The game is over")
        index = self._parse_cell(cell_index)
        new_status = game.place_mark(index)
        if new_status == GameStatus.X_WINS:
            self.get_score().record_win("X")
        elif new_status == GameStatus.O_WINS:
            self.get_score().record_win("O")
        elif new_status == GameStatus.DRAW:
            self.get_score().record_draw()
        self.repository.save(game)
        return game

    def new_game(self) -> Game:  # trace: OP-008
        """new_game (rules: BR-006)."""
        game = self.repository.get()
        game.reset()
        self.repository.save(game)
        return game

    @staticmethod
    def get_instance() -> GameService:  # trace: OP-021
        """get_instance."""
        if GameService._instance is None:
            GameService()
        return GameService._instance

    def _parse_cell(self, cell_index: str) -> int:
        if cell_index is None:
            raise MoveError("Invalid cell")
        text = str(cell_index).strip()
        if not text:
            raise MoveError("Invalid cell")
        try:
            index = int(text)
        except (TypeError, ValueError):
            raise MoveError("Invalid cell")
        if not 0 <= index < BOARD_SIZE:
            raise MoveError("Invalid cell")
        return index
