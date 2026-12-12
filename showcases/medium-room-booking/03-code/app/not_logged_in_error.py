"""NotLoggedInError: Raised when a request has no valid session; the controller redirects to /login."""

from __future__ import annotations

from typing import TYPE_CHECKING


class NotLoggedInError(Exception):  # trace: CLS-012
    """Raised when a request has no valid session; the controller redirects to /login."""

    def __init__(self, message: str | None = None) -> None:
        super().__init__(*[v for v in (message,) if v is not None])
        self.message = message  # trace: ATT-030
