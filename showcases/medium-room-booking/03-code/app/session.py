"""Session: A server-side session row mapping a random session id to an account, with an optional flash message."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING


@dataclass
class Session:  # trace: CLS-008
    """A server-side session row mapping a random session id to an account, with an optional flash message."""

    session_id: str  # trace: ATT-023
    created_at: datetime  # trace: ATT-022
    account_id: int | None = None  # trace: ATT-021
    flash: str | None = None  # trace: ATT-028
