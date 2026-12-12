"""RoomStatus (status values)."""

from enum import Enum


class RoomStatus(str, Enum):  # trace: ENM-002
    ACTIVE = "active"
    INACTIVE = "inactive"

    @classmethod
    def _missing_(cls, value):
        text = str(value).strip().casefold()
        for member in cls:
            if text in (member.value.casefold(), member.name.casefold()):
                return member
        return None
