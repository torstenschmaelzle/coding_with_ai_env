"""AppError: Raised or returned when a rule rejects a request; carries the status code, the messages shown on the page and an optional redirect location."""

from __future__ import annotations

from typing import TYPE_CHECKING


class AppError(Exception):  # trace: CLS-008
    """Raised or returned when a rule rejects a request; carries the status code, the messages shown on the page and an optional redirect location."""

    def __init__(self, messages: list[str] | None = None, status_code: int | None = None, location: str | None | None = None) -> None:
        self.location = location  # trace: ATT-024
        super().__init__(*[v for v in (messages, status_code,) if v is not None])
        self.messages = messages  # trace: ATT-023
        self.status_code = status_code  # trace: ATT-022
