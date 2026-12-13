"""Cell: One square of the board with its index and its mark."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING


@dataclass
class Cell:  # trace: CLS-002
    """One square of the board with its index and its mark."""

    index: int  # trace: ATT-003
    mark: str  # trace: ATT-004

    def is_empty(self) -> bool:  # trace: OP-007
        """is_empty (rules: BR-003)."""
        return not self.mark

    def set_mark(self, mark: str) -> None:  # trace: OP-008
        """set_mark (rules: BR-008)."""
        self.mark = mark

    def mark_text(self) -> str:  # trace: OP-019
        """mark_text."""
        return self.mark
