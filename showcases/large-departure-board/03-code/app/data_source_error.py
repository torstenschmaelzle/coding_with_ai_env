"""DataSourceError: Raised when the data source errors or times out; triggers the stale-data fallback."""

from __future__ import annotations

from typing import TYPE_CHECKING

from app.board_error import BoardError


class DataSourceError(BoardError):  # trace: CLS-011
    """Raised when the data source errors or times out; triggers the stale-data fallback."""

    def __init__(self, message: str | None = None) -> None:
        super().__init__(*[v for v in (message,) if v is not None])
        self.message = message  # trace: ATT-021
