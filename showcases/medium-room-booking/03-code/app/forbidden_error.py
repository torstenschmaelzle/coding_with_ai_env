"""ForbiddenError: Raised when a logged-in user lacks the required role; the controller answers 403."""

from __future__ import annotations

from typing import TYPE_CHECKING


class ForbiddenError(Exception):  # trace: CLS-013
    """Raised when a logged-in user lacks the required role; the controller answers 403."""

    def __init__(self, message: str | None = None) -> None:
        super().__init__(*[v for v in (message,) if v is not None])
        self.message = message  # trace: ATT-031
