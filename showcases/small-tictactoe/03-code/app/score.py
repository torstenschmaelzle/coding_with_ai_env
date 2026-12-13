"""Score: The tally of wins for X, wins for O and draws since the server started."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING


@dataclass
class Score:  # trace: CLS-007
    """The tally of wins for X, wins for O and draws since the server started."""

    x_wins: int = 0  # trace: ATT-011
    o_wins: int = 0  # trace: ATT-012
    draws: int = 0  # trace: ATT-013

    def init(self) -> None:  # trace: OP-018
        """__init__ (rules: BR-007)."""
        self.x_wins = 0
        self.o_wins = 0
        self.draws = 0

    def record_win(self, mark: str) -> None:  # trace: OP-019
        """record_win (rules: BR-007)."""
        if mark == "X":
            self.x_wins += 1
        elif mark == "O":
            self.o_wins += 1
        else:
            raise ValueError("A win belongs to X or O")

    def record_draw(self) -> None:  # trace: OP-020
        """record_draw (rules: BR-007)."""
        self.draws += 1

    def summary(self) -> str:  # trace: OP-023
        """summary (rules: BR-007)."""
        return f"Score: X {self.x_wins} · O {self.o_wins} · Draws {self.draws}"
