"""TransportClient: Fetches the stationboard of a stop from the Swiss transport API with a 5 s timeout."""

from __future__ import annotations

from typing import TYPE_CHECKING
from datetime import datetime
from zoneinfo import ZoneInfo
import httpx
from app.board_snapshot import BoardSnapshot
from app.departure import Departure
from app.transport_error import TransportError

if TYPE_CHECKING:
    from app.board_snapshot import BoardSnapshot


DEFAULT_BASE_URL = "https://transport.opendata.ch/v1"


DEFAULT_TIMEOUT = 5.0


TZ = ZoneInfo("Europe/Zurich")


class TransportClient:  # trace: CLS-005
    """Fetches the stationboard of a stop from the Swiss transport API with a 5 s timeout."""

    def __init__(self, base_url: str | None = None, timeout_seconds: float | None = None) -> None:  # trace: OP-021
        self.base_url = base_url if base_url is not None else DEFAULT_BASE_URL  # trace: ATT-014
        self.timeout_seconds = timeout_seconds if timeout_seconds is not None else DEFAULT_TIMEOUT  # trace: ATT-015

    def fetch_stationboard(self, stop_id: str) -> BoardSnapshot:  # trace: OP-005
        """fetch_stationboard (rules: BR-005, BR-007)."""
        url = f"{self.base_url}/stationboard"
        params = {"station": stop_id, "limit": 20}
        try:
            response = httpx.get(url, params=params, timeout=self.timeout_seconds)
            response.raise_for_status()
            data = response.json()
        except Exception as e:
            raise TransportError(f"Transport API error: {e}") from e

        if not isinstance(data, dict):
            data = {}
        station = data.get("station") or {}
        if not isinstance(station, dict):
            station = {}
        station_name = station.get("name") or ""
        stationboard = data.get("stationboard") or []
        if not isinstance(stationboard, list):
            stationboard = []
        departures = []
        for entry in stationboard:
            if not isinstance(entry, dict):
                continue
            line = entry.get("name", "") or entry.get("number", "")
            destination = entry.get("to", "") or ""
            stop = entry.get("stop") or {}
            if not isinstance(stop, dict):
                stop = {}
            departure_str = stop.get("departure") or stop.get("departureTimestamp")
            if not departure_str:
                continue
            try:
                scheduled = datetime.fromisoformat(departure_str)
                if scheduled.tzinfo is not None:
                    scheduled = scheduled.astimezone(TZ).replace(tzinfo=None)
            except (ValueError, TypeError):
                continue
            platform = stop.get("platform")
            if platform is not None:
                platform = str(platform)
                if platform == "":
                    platform = None
            departures.append(Departure(
                line=line,
                destination=destination,
                scheduled_time=scheduled,
                countdown_minutes=0,
                platform=platform,
            ))
        return BoardSnapshot(
            stop_id=stop_id,
            station_name=station_name,
            stale=False,
            fetched_at=None,
            error=None,
            departures=departures,
        )
