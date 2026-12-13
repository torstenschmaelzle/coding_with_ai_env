"""Cell: One square of the board: its index and the mark it holds, if any."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING


@dataclass
class Cell:  # trace: CLS-002
    """One square of the board: its index and the mark it holds, if any."""

    index: int  # trace: ATT-004
    mark: str  # trace: ATT-005

    def is_empty(self) -> bool:  # trace: OP-005
        """is_empty (rules: BR-004)."""
        return not str(self.mark).strip()

    def set_mark(self, mark: str) -> None:  # trace: OP-024
        """set_mark (rules: BR-004)."""
        self.mark = mark
