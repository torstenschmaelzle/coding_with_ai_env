"""BookingStatus (status values)."""

from enum import Enum


class BookingStatus(str, Enum):  # trace: ENM-001
    CONFIRMED = "confirmed"
    CANCELLED = "cancelled"

    @classmethod
    def _missing_(cls, value):
        text = str(value).strip().casefold()
        for member in cls:
            if text in (member.value.casefold(), member.name.casefold()):
                return member
        return None
