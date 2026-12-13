"""GameStatus (status values)."""

from enum import Enum


class GameStatus(str, Enum):  # trace: ENM-001
    TURN_X = "TURN_X"
    TURN_O = "TURN_O"
    X_WINS = "X_WINS"
    O_WINS = "O_WINS"
    DRAW = "DRAW"

    @classmethod
    def _missing_(cls, value):
        text = str(value).strip().casefold()
        for member in cls:
            if text in (member.value.casefold(), member.name.casefold()):
                return member
        return None
