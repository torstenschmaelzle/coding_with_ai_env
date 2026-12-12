"""Cell: One square of the board."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING
from dataclasses import dataclass

if TYPE_CHECKING:
    from app.mark import Mark


@dataclass
class Cell:  # trace: CLS-003
    """One square of the board."""

    position: int  # trace: ATT-006
    mark: Mark  # trace: ATT-007

    def is_empty(self) -> bool:  # trace: OP-009
        """is_empty (rules: BR-002)."""
        from app.mark import Mark
        return self.mark == Mark.EMPTY

    def place(self, mark: Mark) -> None:  # trace: OP-010
        """place (rules: BR-002)."""
        from app.invalid_move_error import InvalidMoveError
        if not self.is_empty():
            raise InvalidMoveError("That cell is already taken")
        self.mark = mark
