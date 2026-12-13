"""GameService: Owns the rules: validates a move, applies it, detects win and draw, updates the score and resets the game."""

from __future__ import annotations

from typing import TYPE_CHECKING
from app.score import Score
from app.game import Game
from app.game_status import GameStatus
from app.move_error import MoveError

from app.game_store import GameStore


_VALID_CELLS = frozenset(str(i) for i in range(9))


class GameService:  # trace: CLS-003
    """Owns the rules: validates a move, applies it, detects win and draw, updates the score and resets the game."""

    def __init__(self, game_store: GameStore | None = None) -> None:
        self.game_store = game_store if game_store is not None else GameStore()

    def get_game(self) -> Game:  # trace: OP-009
        """get_game (rules: BR-010)."""
        game = self.game_store.load()
        if game is None:
            game = Game(GameStatus.TURN_X)
            self.game_store.save(game)
        return game

    def get_score(self) -> Score:  # trace: OP-020
        """get_score (rules: BR-010)."""
        score = self.game_store.load_score()
        if score is None:
            score = Score(x_wins=0, o_wins=0, draws=0)
            self.game_store.save_score(score)
        return score

    def play_move(self, cell: str) -> Game:  # trace: OP-010
        """play_move (rules: BR-002, BR-003, BR-004, BR-005, BR-006, BR-009, BR-012)."""
        game = self.get_game()
        if game.is_over():
            raise MoveError("The game is over")
        index = self.parse_cell(cell)
        if not game.cell_at(index).is_empty():
            raise MoveError("That cell is taken")
        game.apply_move(index)
        if game.is_over():
            score = self.get_score()
            score.record_result(game.status())
            self.game_store.save_score(score)
        self.game_store.save(game)
        return game

    def new_game(self) -> Game:  # trace: OP-011
        """new_game (rules: BR-001, BR-007, BR-013)."""
        game = self.get_game()
        game.reset()
        self.game_store.save(game)
        return game

    def parse_cell(self, cell: str) -> int:  # trace: OP-018
        """parse_cell (rules: BR-009)."""
        text = "" if cell is None else str(cell)
        if text not in _VALID_CELLS:
            raise MoveError("Invalid cell")
        return int(text)
