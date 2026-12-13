"""HealthController: Answers the container healthcheck."""

from __future__ import annotations

from typing import TYPE_CHECKING
from app.controller_result import ControllerResult


class HealthController:  # trace: CLS-028
    """Answers the container healthcheck."""

    def get_health(self) -> ControllerResult:  # trace: OP-096
        """get_health — route: GET /health."""
        return ControllerResult.page('{"status": "ok"}', 200)
