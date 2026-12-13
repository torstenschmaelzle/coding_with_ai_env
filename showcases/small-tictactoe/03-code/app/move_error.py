"""MoveError: Raised when a move is rejected; carries the message shown once in the response."""

from __future__ import annotations

from typing import TYPE_CHECKING


class MoveError(Exception):  # trace: CLS-006
    """Raised when a move is rejected; carries the message shown once in the response."""

    def __init__(self, message: str | None = None) -> None:
        super().__init__(*[v for v in (message,) if v is not None])
        self.message = message  # trace: ATT-006
