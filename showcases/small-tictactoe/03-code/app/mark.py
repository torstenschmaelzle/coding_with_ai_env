"""Mark (status values)."""

from enum import Enum


class Mark(str, Enum):  # trace: ENM-001
    X = "X"
    O = "O"
    EMPTY = "EMPTY"

    @classmethod
    def _missing_(cls, value):
        text = str(value).strip().casefold()
        for member in cls:
            if text in (member.value.casefold(), member.name.casefold()):
                return member
        return None
