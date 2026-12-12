"""PageResponse: A rendered HTML page and its HTTP status code."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING


@dataclass
class PageResponse:  # trace: CLS-008
    """A rendered HTML page and its HTTP status code."""

    body: str  # trace: ATT-013
    status_code: int  # trace: ATT-014
