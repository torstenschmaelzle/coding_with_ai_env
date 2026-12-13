"""Student: A user with the student role who books rooms."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from app.user import User


@dataclass
class Student(User):  # trace: CLS-010
    """A user with the student role who books rooms."""

    pass
