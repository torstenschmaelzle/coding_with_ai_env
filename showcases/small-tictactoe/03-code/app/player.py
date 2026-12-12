"""Player (status values)."""

from enum import Enum


class Player(str, Enum):  # trace: ENM-003
    X = "X"
    O = "O"

    @classmethod
    def _missing_(cls, value):
        text = str(value).strip().casefold()
        for member in cls:
            if text in (member.value.casefold(), member.name.casefold()):
                return member
        return None
