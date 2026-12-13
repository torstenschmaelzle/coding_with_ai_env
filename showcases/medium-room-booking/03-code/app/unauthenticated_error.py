"""UnauthenticatedError: Raised when a request has no valid session; mapped to a 303 redirect to /login."""

from __future__ import annotations

from typing import TYPE_CHECKING


class UnauthenticatedError(Exception):  # trace: CLS-032
    """Raised when a request has no valid session; mapped to a 303 redirect to /login."""

    def __init__(self, message: str | None = None) -> None:
        super().__init__(*[v for v in (message,) if v is not None])
        self.message = message  # trace: ATT-040
