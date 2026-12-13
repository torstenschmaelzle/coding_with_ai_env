"""MoveError: Raised when a move is refused: invalid cell, taken cell or game over."""

from __future__ import annotations

from typing import TYPE_CHECKING


class MoveError(Exception):  # trace: CLS-006
    """Raised when a move is refused: invalid cell, taken cell or game over."""

    def __init__(self, message: str | None = None) -> None:
        super().__init__(*[v for v in (message,) if v is not None])
        self.message = message  # trace: ATT-009

    def init(self, message: str) -> None:  # trace: OP-022
        """__init__ (rules: BR-004, BR-005)."""
        self.message = message
        self.args = (message,)
