"""Score: Running count of X wins, O wins and draws."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.game_status import GameStatus


@dataclass
class Score:  # trace: CLS-010
    """Running count of X wins, O wins and draws."""

    x_wins: int  # trace: ATT-017
    o_wins: int  # trace: ATT-018
    draws: int  # trace: ATT-019

    def record(self, status: GameStatus) -> None:  # trace: OP-024
        """record (rules: BR-003)."""
        from app.game_status import GameStatus
        if status == GameStatus.X_WINS:
            self.x_wins += 1
        elif status == GameStatus.O_WINS:
            self.o_wins += 1
        elif status == GameStatus.DRAW:
            self.draws += 1
