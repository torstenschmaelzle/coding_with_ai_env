"""TransportError: Raised when the transport API fails or times out."""

from __future__ import annotations

from typing import TYPE_CHECKING


class TransportError(Exception):  # trace: CLS-009
    """Raised when the transport API fails or times out."""

    def __init__(self, message: str | None = None) -> None:
        super().__init__(*[v for v in (message,) if v is not None])
        self.message = message  # trace: ATT-021
