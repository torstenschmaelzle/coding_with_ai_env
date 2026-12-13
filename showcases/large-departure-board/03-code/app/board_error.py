"""BoardError: Base error carrying an HTTP status code and a user-facing message."""

from __future__ import annotations

from typing import TYPE_CHECKING


class BoardError(Exception):  # trace: CLS-009
    """Base error carrying an HTTP status code and a user-facing message."""

    def __init__(self, message: str | None = None, status_code: int | None = None) -> None:
        super().__init__(*[v for v in (message, status_code,) if v is not None])
        self.message = message  # trace: ATT-017
        self.status_code = status_code  # trace: ATT-018
