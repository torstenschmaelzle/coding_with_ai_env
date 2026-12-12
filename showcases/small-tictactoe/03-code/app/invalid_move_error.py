"""InvalidMoveError: Raised when a move is rejected; carries the unchanged game and a user-facing message."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.game import Game


class InvalidMoveError(Exception):  # trace: CLS-007
    """Raised when a move is rejected; carries the unchanged game and a user-facing message."""

    def __init__(self, message: str | None = None, game: Game | None | None = None) -> None:
        self.game = game  # trace: ATT-021
        super().__init__(*[v for v in (message,) if v is not None])
        self.message = message  # trace: ATT-012
