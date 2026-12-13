"""Stop: A stop with its id and station name."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING


@dataclass
class Stop:  # trace: CLS-001
    """A stop with its id and station name."""

    stop_id: str  # trace: ATT-001
    name: str  # trace: ATT-002
