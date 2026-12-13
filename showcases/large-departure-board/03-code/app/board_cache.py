"""BoardCache: In-memory cache of the last successful board per stop; nothing survives a restart."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.board import Board


class BoardCache:  # trace: CLS-013
    """In-memory cache of the last successful board per stop; nothing survives a restart."""

    def __init__(self, entries: dict | None = None) -> None:
        self.entries = entries if entries is not None else {}  # trace: ATT-025

    def get(self, stop_name: str) -> Board | None:  # trace: OP-029
        """get (rules: BR-005, BR-012)."""
        return self.entries.get(stop_name)

    def put(self, stop_name: str, board: Board) -> None:  # trace: OP-030
        """put (rules: BR-005, BR-012)."""
        self.entries[stop_name] = board

    def clear(self) -> None:  # trace: OP-031
        """clear (rules: BR-012)."""
        self.entries.clear()
