"""ControllerResultKind (status values)."""

from enum import Enum


class ControllerResultKind(str, Enum):  # trace: ENM-005
    PAGE = "page"
    REDIRECT = "redirect"
    FORBIDDEN = "forbidden"

    @classmethod
    def _missing_(cls, value):
        text = str(value).strip().casefold()
        for member in cls:
            if text in (member.value.casefold(), member.name.casefold()):
                return member
        return None
