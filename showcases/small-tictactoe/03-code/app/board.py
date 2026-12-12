"""Board: The 3x3 grid of cells."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.cell import Cell


if TYPE_CHECKING:
    from app.cell import Cell
    from app.mark import Mark


WINNING_LINES = [
    (1, 2, 3), (4, 5, 6), (7, 8, 9),
    (1, 4, 7), (2, 5, 8), (3, 6, 9),
    (1, 5, 9), (3, 5, 7),
]


def _new_cells() -> list:
    from app.cell import Cell
    from app.mark import Mark
    return [Cell(position=i, mark=Mark.EMPTY) for i in range(1, 10)]


@dataclass
class Board:  # trace: CLS-002
    """The 3x3 grid of cells."""

    cells: list[Cell] = field(default_factory=list)  # trace: ATT-005

    def is_full(self) -> bool:  # trace: OP-006
        """is_full (rules: BR-003)."""
        return all(not cell.is_empty() for cell in self.cells)

    def clear(self) -> None:  # trace: OP-008
        """clear (rules: BR-005)."""
        from app.mark import Mark
        for cell in self.cells:
            cell.mark = Mark.EMPTY

    def cell_at(self, position: int) -> Cell:  # trace: OP-028
        """cell_at (rules: BR-002)."""
        for cell in self.cells:
            if cell.position == position:
                return cell
        raise ValueError(f"No cell at position {position}")

    def _cell(self, position: int) -> Cell:
        for cell in self.cells:
            if cell.position == position:
                return cell
        raise ValueError(f"No cell at position {position}")
