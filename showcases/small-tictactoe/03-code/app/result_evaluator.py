"""ResultEvaluator: Checks the board for a winning line or a draw."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.board import Board
    from app.mark import Mark
    from app.game_status import GameStatus


class ResultEvaluator:  # trace: CLS-011
    """Checks the board for a winning line or a draw."""

    def winning_mark(self, board: Board) -> Mark | None:  # trace: OP-026
        """winning_mark (rules: BR-003)."""
        from app.board import WINNING_LINES
        from app.mark import Mark

        for line in WINNING_LINES:
            marks = [board.cell_at(position).mark for position in line]
            first = marks[0]
            if first == Mark.EMPTY:
                continue
            if all(mark == first for mark in marks):
                return Mark(first.value)
        return None

    def evaluate_status(self, board: Board) -> GameStatus:  # trace: OP-027
        """evaluate_status (rules: BR-003)."""
        from app.game_status import GameStatus
        from app.mark import Mark

        winner = self.winning_mark(board)
        if winner == Mark.X:
            return GameStatus.X_WINS
        if winner == Mark.O:
            return GameStatus.O_WINS
        if board.is_full():
            return GameStatus.DRAW
        return GameStatus.IN_PROGRESS
