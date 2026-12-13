"""Score: Counts games won by X, games won by O and drawn games since the server started."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING
from dataclasses import dataclass
from app.game_status import GameStatus


@dataclass
class Score:  # trace: CLS-007
    """Counts games won by X, games won by O and drawn games since the server started."""

    x_wins: int  # trace: ATT-008
    o_wins: int  # trace: ATT-009
    draws: int  # trace: ATT-010

    def record_result(self, status: GameStatus) -> None:  # trace: OP-023
        """record_result (rules: BR-013)."""
        status = GameStatus(status)
        if status == GameStatus.X_WINS:
            self.x_wins += 1
        elif status == GameStatus.O_WINS:
            self.o_wins += 1
        elif status == GameStatus.DRAW:
            self.draws += 1

    def text(self) -> str:  # trace: OP-024
        """text."""
        return f"Score: X {self.x_wins} \u00b7 O {self.o_wins} \u00b7 Draws {self.draws}"
