"""ValidationError: Raised when a user input or a business rule check fails; the message is shown on the page."""

from __future__ import annotations

from typing import TYPE_CHECKING


class ValidationError(Exception):  # trace: CLS-029
    """Raised when a user input or a business rule check fails; the message is shown on the page."""

    def __init__(self, message: str | None = None) -> None:
        super().__init__(*[v for v in (message,) if v is not None])
        self.message = message  # trace: ATT-035
