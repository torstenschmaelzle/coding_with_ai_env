"""Game: The single game: nine cells, whose turn it is, and the result once it ends."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING
from app.game_status import GameStatus

if TYPE_CHECKING:
    from app.cell import Cell


_WIN_LINES = (
    (0, 1, 2),
    (3, 4, 5),
    (6, 7, 8),
    (0, 3, 6),
    (1, 4, 7),
    (2, 5, 8),
    (0, 4, 8),
    (2, 4, 6),
)


def _new_cells() -> list["Cell"]:
    from app.cell import Cell

    return [Cell(index=i, mark="") for i in range(9)]


@dataclass
class Game:  # trace: CLS-001
    """The single game: nine cells, whose turn it is, and the result once it ends."""

    status: GameStatus  # trace: ATT-002
    cells: list[Cell] = field(default_factory=_new_cells)  # trace: ATT-001

    def cell_at(self, index: int) -> Cell:  # trace: OP-001
        """cell_at."""
        return self.cells[index]

    def is_over(self) -> bool:  # trace: OP-002
        """is_over (rules: BR-006)."""
        return self._status in (GameStatus.X_WINS, GameStatus.O_WINS, GameStatus.DRAW)

    def apply_move(self, index: int) -> None:  # trace: OP-003
        """apply_move (rules: BR-002, BR-003, BR-004, BR-005, BR-008)."""
        mark = "X" if self._status == GameStatus.TURN_X else "O"
        self.cell_at(index).set_mark(mark)
        self.evaluate()
        if not self.is_over():
            self._status = GameStatus.TURN_O if mark == "X" else GameStatus.TURN_X

    def evaluate(self) -> None:  # trace: OP-004
        """evaluate (rules: BR-004, BR-005)."""
        for a, b, c in _WIN_LINES:
            mark = self.cells[a].mark
            if mark and mark == self.cells[b].mark == self.cells[c].mark:
                self._status = GameStatus.X_WINS if mark == "X" else GameStatus.O_WINS
                return
        if all(not cell.is_empty() for cell in self.cells):
            self._status = GameStatus.DRAW

    def status_text(self) -> str:  # trace: OP-005
        """status_text."""
        return {
            GameStatus.TURN_X: "Turn: X",
            GameStatus.TURN_O: "Turn: O",
            GameStatus.X_WINS: "X wins",
            GameStatus.O_WINS: "O wins",
            GameStatus.DRAW: "Draw",
        }[self._status]

    def reset(self) -> None:  # trace: OP-006
        """reset (rules: BR-001, BR-007)."""
        self.cells = _new_cells()
        self._status = GameStatus.TURN_X

    def status(self) -> GameStatus:  # trace: OP-025
        """status."""
        return self._status

    def __post_init__(self) -> None:
        if not self.cells:
            self.cells = _new_cells()

    def __init__(self, status: GameStatus, cells: list[Cell] | None=None) -> None:
        self._status: GameStatus = status  # trace: ATT-002
        self.cells: list[Cell] = cells if cells else _new_cells()  # trace: ATT-001
