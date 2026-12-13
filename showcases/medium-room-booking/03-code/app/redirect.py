"""Redirect: A 303 answer with a Location header and the session cookie to set."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING


@dataclass
class Redirect:  # trace: CLS-010
    """A 303 answer with a Location header and the session cookie to set."""

    status_code: int  # trace: ATT-025
    location: str  # trace: ATT-026
    cookies: list[str] = field(default_factory=list)  # trace: ATT-028
