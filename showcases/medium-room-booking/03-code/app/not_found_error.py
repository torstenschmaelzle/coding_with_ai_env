"""NotFoundError: Raised when a room or booking id does not exist; mapped to a 404 page."""

from __future__ import annotations

from typing import TYPE_CHECKING


class NotFoundError(Exception):  # trace: CLS-030
    """Raised when a room or booking id does not exist; mapped to a 404 page."""

    def __init__(self, message: str | None = None) -> None:
        super().__init__(*[v for v in (message,) if v is not None])
        self.message = message  # trace: ATT-036
