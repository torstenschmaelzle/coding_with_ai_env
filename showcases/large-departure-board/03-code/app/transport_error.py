"""TransportError: Raised when the transport API times out, is unreachable, answers non-2xx or returns malformed JSON."""

from __future__ import annotations

from typing import TYPE_CHECKING


class TransportError(Exception):  # trace: CLS-017
    """Raised when the transport API times out, is unreachable, answers non-2xx or returns malformed JSON."""

    def __init__(self, message: str | None = None) -> None:
        super().__init__(*[v for v in (message,) if v is not None])
        self.message = message  # trace: ATT-046
