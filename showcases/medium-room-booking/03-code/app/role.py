"""Role (status values)."""

from enum import Enum


class Role(str, Enum):  # trace: ENM-004
    STUDENT = "student"
    STAFF = "staff"

    @classmethod
    def _missing_(cls, value):
        text = str(value).strip().casefold()
        for member in cls:
            if text in (member.value.casefold(), member.name.casefold()):
                return member
        return None
