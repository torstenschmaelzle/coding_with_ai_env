"""UnknownStopError: Raised when the data source does not know the stop; maps to HTTP 404."""

from __future__ import annotations

from typing import TYPE_CHECKING

from app.board_error import BoardError


class UnknownStopError(BoardError):  # trace: CLS-010
    """Raised when the data source does not know the stop; maps to HTTP 404."""

    pass

    def __init__(self) -> None:
        super().__init__("Unknown stop", 404)
