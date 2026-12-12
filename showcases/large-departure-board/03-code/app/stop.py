"""Stop: A built-in St. Gallen stop with its id and display name."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING


@dataclass
class Stop:  # trace: CLS-001
    """A built-in St. Gallen stop with its id and display name."""

    id: str  # trace: ATT-025
    name: str  # trace: ATT-026
