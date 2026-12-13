"""ForbiddenError: Raised when the logged-in user has the wrong role; mapped to HTTP 403."""

from __future__ import annotations

from typing import TYPE_CHECKING


class ForbiddenError(Exception):  # trace: CLS-033
    """Raised when the logged-in user has the wrong role; mapped to HTTP 403."""

    def __init__(self, message: str | None = None) -> None:
        super().__init__(*[v for v in (message,) if v is not None])
        self.message = message  # trace: ATT-041
