"""TransportDataSource: Interface for fetching departures for a stop; replaced by a fake in tests."""

from __future__ import annotations

from typing import TYPE_CHECKING
from datetime import datetime
import httpx
from app.departure import Departure


API_URL = "https://transport.opendata.ch/v1/stationboard"


class TransportDataSource:  # trace: CLS-007
    """Interface for fetching departures for a stop; replaced by a fake in tests."""

    def fetch_departures(self, stop_name: str, timeout_seconds: float) -> list[Departure]:  # trace: OP-015
        """fetch_departures (rules: BR-004, BR-006)."""
        return self._fetch_departures(stop_name, timeout_seconds)

    def _fetch_departures(self, stop_name: str, timeout_seconds: float) -> list[Departure]:
        raise NotImplementedError
