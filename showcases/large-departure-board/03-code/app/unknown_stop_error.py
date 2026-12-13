"""UnknownStopError: Raised when a stop id is not all digits or the API returns no station and no departures."""

from __future__ import annotations

from typing import TYPE_CHECKING


class UnknownStopError(Exception):  # trace: CLS-008
    """Raised when a stop id is not all digits or the API returns no station and no departures."""

    def __init__(self, message: str | None = None) -> None:
        super().__init__(*[v for v in (message,) if v is not None])
        self.message = message  # trace: ATT-019
