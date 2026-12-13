"""ControllerResult: What a controller operation returns: a rendered page, a redirect or a forbidden answer."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING
from app.controller_result_kind import ControllerResultKind


@dataclass
class ControllerResult:  # trace: CLS-034
    """What a controller operation returns: a rendered page, a redirect or a forbidden answer."""

    kind: ControllerResultKind  # trace: ATT-042
    status: int  # trace: ATT-045
    clear_cookie: bool  # trace: ATT-047
    body: str | None = None  # trace: ATT-043
    redirect_url: str | None = None  # trace: ATT-044
    set_cookie: str | None = None  # trace: ATT-046

    @staticmethod
    def page(body: str, status: int) -> ControllerResult:  # trace: OP-105
        """page."""
        return ControllerResult(
            kind=ControllerResultKind.PAGE,
            status=status,
            clear_cookie=False,
            body=body,
        )

    @staticmethod
    def redirect(url: str, set_cookie: str | None, clear_cookie: bool) -> ControllerResult:  # trace: OP-106
        """redirect."""
        return ControllerResult(
            kind=ControllerResultKind.REDIRECT,
            status=303,
            clear_cookie=clear_cookie,
            redirect_url=url,
            set_cookie=set_cookie,
        )

    @staticmethod
    def forbidden() -> ControllerResult:  # trace: OP-107
        """forbidden."""
        return ControllerResult(
            kind=ControllerResultKind.FORBIDDEN,
            status=403,
            clear_cookie=False,
            body="Forbidden",
        )

    @staticmethod
    def not_found(message: str) -> ControllerResult:  # trace: OP-111
        """not_found."""
        return ControllerResult(
            kind=ControllerResultKind.PAGE,
            status=404,
            clear_cookie=False,
            body=message,
        )
