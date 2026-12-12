"""TransportClient: Calls the Swiss transport API for one stop with a 5 s timeout and turns every failure into a TransportError."""

from __future__ import annotations

from typing import TYPE_CHECKING
import os
from datetime import datetime, timezone, timedelta
import httpx
from app.departure import Departure
from app.transport_error import TransportError

if TYPE_CHECKING:
    from app.departure import Departure


def _parse_dt(s: str) -> datetime:
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


class TransportClient:  # trace: CLS-013
    """Calls the Swiss transport API for one stop with a 5 s timeout and turns every failure into a TransportError."""

    def __init__(self, base_url: str | None = None, timeout_seconds: int | None = None) -> None:
        if base_url is None:
            base_url = os.environ.get("TRANSPORT_API_BASE_URL", "https://transport.opendata.ch/v1")
        self.base_url = base_url.rstrip("/")  # trace: ATT-043
        self.timeout_seconds = timeout_seconds if timeout_seconds is not None else 5  # trace: ATT-044

    def fetch_departures(self, stop_id: str) -> list[Departure]:  # trace: OP-022
        """fetch_departures (rules: BR-004)."""
        url = f"{self.base_url}/stationboard"
        params = {"station": stop_id, "limit": 20}
        try:
            resp = httpx.get(url, params=params, timeout=self.timeout_seconds)
            if resp.status_code < 200 or resp.status_code >= 300:
                raise TransportError("Transport API unavailable")
            data = resp.json()
        except TransportError:
            raise
        except Exception:
            raise TransportError("Transport API unavailable")
        return self._parse(data)

    def _parse(self, data) -> list[Departure]:
        if isinstance(data, list):
            items = data
        elif isinstance(data, dict):
            if "stationboard" in data:
                items = data["stationboard"]
            elif "departures" in data:
                items = data["departures"]
            else:
                items = []
        else:
            raise TransportError("Transport API unavailable")
        deps = []
        for item in items:
            try:
                deps.append(self._parse_item(item))
            except Exception:
                raise TransportError("Transport API unavailable")
        return deps

    def _parse_item(self, item: dict) -> Departure:
        stop = item.get("stop") if isinstance(item.get("stop"), dict) else {}
        scheduled_str = (
            stop.get("departure") or stop.get("scheduled")
            or item.get("departure") or item.get("scheduled") or item.get("scheduled_time")
        )
        expected_str = (
            stop.get("expected")
            or item.get("expected") or item.get("expected_time")
        )
        if scheduled_str is None and expected_str is None:
            raise ValueError("missing times")
        scheduled = _parse_dt(scheduled_str) if scheduled_str else _parse_dt(expected_str)
        delay = stop.get("delay")
        if delay is None:
            delay = item.get("delay", item.get("delay_minutes", 0))
        delay = int(delay or 0)
        expected = _parse_dt(expected_str) if expected_str else scheduled + timedelta(minutes=delay)
        line = str(item.get("name") or item.get("number") or item.get("line") or "")
        destination = str(item.get("to") or item.get("destination") or "")
        platform = str(stop.get("platform") or item.get("platform") or "")
        category = str(item.get("category") or "")
        return Departure(
            line=line,
            destination=destination,
            expected_time=expected,
            scheduled_time=scheduled,
            delay_minutes=delay,
            platform=platform,
            category=category,
            countdown_minutes=0,
        )
