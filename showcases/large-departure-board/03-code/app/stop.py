"""Stop: A public transport stop with its display name."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING


@dataclass
class Stop:  # trace: CLS-001
    """A public transport stop with its display name."""

    name: str  # trace: ATT-001
