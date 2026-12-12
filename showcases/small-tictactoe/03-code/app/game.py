"""Game: The shared game state: board, turn, status and score."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING
from dataclasses import dataclass

if TYPE_CHECKING:
    from app.board import Board
    from app.score import Score
    from app.game_status import GameStatus
    from app.player import Player


if TYPE_CHECKING:
    from app.board import Board
    from app.cell import Cell
    from app.score import Score
    from app.game_status import GameStatus
    from app.player import Player


if TYPE_CHECKING:
    from app.board import Board
    from app.cell import Cell
    from app.score import Score
    from app.mark import Mark
    from app.game_status import GameStatus


if TYPE_CHECKING:
    from app.board import Board
    from app.cell import Cell
    from app.mark import Mark
    from app.game_status import GameStatus


@dataclass
class Game:  # trace: CLS-001
    """The shared game state: board, turn, status and score."""

    board: Board  # trace: ATT-001
    current_turn: Player  # trace: ATT-002
    status: GameStatus  # trace: ATT-003
    score: Score  # trace: ATT-016

    def is_over(self) -> bool:  # trace: OP-001
        """is_over (rules: BR-003, BR-004)."""
        from app.game_status import GameStatus
        return self.status != GameStatus.IN_PROGRESS

    def switch_turn(self) -> None:  # trace: OP-003
        """switch_turn (rules: BR-001)."""
        from app.player import Player
        self.current_turn = Player.O if self.current_turn == Player.X else Player.X

    def apply_status(self, status: GameStatus) -> None:  # trace: OP-025
        """apply_status (rules: BR-003)."""
        self.status = status

    def reset(self) -> None:  # trace: OP-005
        """reset (rules: BR-005)."""
        from app.game_status import GameStatus
        from app.player import Player
        self.board.clear()
        self.current_turn = Player.X
        self.status = GameStatus.IN_PROGRESS
        self._result_recorded = False

    def record_result(self) -> None:  # trace: OP-023
        """record_result (rules: BR-003)."""
        from app.game_status import GameStatus
        if self.status == GameStatus.IN_PROGRESS:
            return
        if getattr(self, "_result_recorded", False):
            return
        self.score.record(self.status)
        self._result_recorded = True

    def __post_init__(self) -> None:
        self._result_recorded = False
