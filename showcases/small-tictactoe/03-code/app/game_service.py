"""GameService: Owns the game rules; validate_move raises InvalidMoveError with message 'That cell is already taken', 'Not your turn', 'Invalid cell' or 'Game over'."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.game import Game
    from app.cell import Cell
    from app.game_repository import GameRepository
    from app.result_evaluator import ResultEvaluator
    from app.player import Player
from app.game_repository import GameRepository
from app.result_evaluator import ResultEvaluator


if TYPE_CHECKING:
    from app.game import Game
    from app.cell import Cell
    from app.game_repository import GameRepository
    from app.mark import Mark


class GameService:  # trace: CLS-004
    """Owns the game rules; validate_move raises InvalidMoveError with message 'That cell is already taken', 'Not your turn', 'Invalid cell' or 'Game over'."""

    def __init__(self, repository: GameRepository | None = None, evaluator: ResultEvaluator | None = None) -> None:
        self.repository = repository if repository is not None else GameRepository()  # trace: ATT-008
        self.evaluator = evaluator if evaluator is not None else ResultEvaluator()  # trace: ATT-020

    def get_game(self) -> Game:  # trace: OP-011
        """get_game (rules: BR-006)."""
        game = self.repository.load()
        if game is None:
            game = self.load_or_create()
        return game

    def place_mark(self, cell: int, player: Player) -> Game:  # trace: OP-012
        """place_mark (rules: BR-001, BR-002, BR-003, BR-004)."""
        from app.mark import Mark

        game = self.get_game()
        target = self.validate_move(game, cell, player)
        target.place(Mark(player.value))
        game.switch_turn()
        status = self.evaluator.evaluate_status(game.board)
        game.apply_status(status)
        game.record_result()
        self.repository.save(game)
        return game

    def new_game(self) -> Game:  # trace: OP-013
        """new_game (rules: BR-005)."""
        game = self.get_game()
        game.reset()
        self.repository.save(game)
        return game

    def load_or_create(self) -> Game:  # trace: OP-014
        """load_or_create (rules: BR-007)."""
        game = self.repository.load()
        if game is None:
            game = self._fresh_game()
            self.repository.save(game)
        return game

    def validate_move(self, game: Game, cell: int, player: Player) -> Cell:  # trace: OP-020
        """validate_move (rules: BR-002, BR-004)."""
        from app.invalid_move_error import InvalidMoveError

        if game.is_over():
            raise InvalidMoveError("The game is over", game)
        if not isinstance(cell, int) or cell < 1 or cell > 9:
            raise InvalidMoveError("Invalid cell", game)
        if player != game.current_turn:
            raise InvalidMoveError("Not your turn", game)
        target = game.board.cell_at(cell)
        if not target.is_empty():
            raise InvalidMoveError("That cell is already taken", game)
        return target

    def _fresh_game(self) -> Game:
        from app.board import Board
        from app.cell import Cell
        from app.game import Game
        from app.game_status import GameStatus
        from app.mark import Mark
        from app.player import Player
        from app.score import Score
        cells = [Cell(position=i, mark=Mark.EMPTY) for i in range(1, 10)]
        return Game(
            board=Board(cells=cells),
            current_turn=Player.X,
            status=GameStatus.IN_PROGRESS,
            score=Score(x_wins=0, o_wins=0, draws=0),
        )
