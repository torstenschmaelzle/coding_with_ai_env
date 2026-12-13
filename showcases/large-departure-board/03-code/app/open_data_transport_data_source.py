"""OpenDataTransportDataSource: Calls transport.opendata.ch /v1/stationboard and derives the line from category and number."""

from __future__ import annotations

from typing import TYPE_CHECKING
import re
from zoneinfo import ZoneInfo
from app.data_source_error import DataSourceError
from app.unknown_stop_error import UnknownStopError
from datetime import datetime
import httpx
from app.departure import Departure

from app.transport_data_source import TransportDataSource


DEFAULT_BASE_URL = "https://transport.opendata.ch/v1/stationboard"


DEFAULT_TIMEOUT_SECONDS = 5.0


ZURICH = ZoneInfo("Europe/Zurich")


def _parse_isoformat(text: str) -> datetime | None:
    """Parse an ISO timestamp, also accepting an offset without a colon ('+0200')."""
    candidate = text.replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(candidate)
    except ValueError:
        pass
    match = re.match(r"^(.*[+-]\d{2})(\d{2})$", candidate)
    if match:
        try:
            return datetime.fromisoformat(match.group(1) + ":" + match.group(2))
        except ValueError:
            return None
    return None


class OpenDataTransportDataSource(TransportDataSource):  # trace: CLS-012
    """Calls transport.opendata.ch /v1/stationboard and derives the line from category and number."""

    def __init__(self, base_url: str | None = None) -> None:
        self.base_url = base_url if base_url is not None else DEFAULT_BASE_URL  # trace: ATT-022

    def fetch_departures(self, stop_name: str, timeout_seconds: float) -> list[Departure]:  # trace: OP-026
        """fetch_departures (rules: BR-004, BR-006, BR-014)."""
        return TransportDataSource.fetch_departures(self, stop_name, timeout_seconds)

    @staticmethod
    def derive_line(category: str | None, number: str | None) -> str:  # trace: OP-027
        """_derive_line (rules: BR-014)."""
        parts = [str(part) for part in (category, number) if part]
        return " ".join(parts)

    def _to_departure(self, entry: dict) -> Departure | None:
        stop_info = entry.get("stop") or {}
        raw_time = stop_info.get("departure")
        if not raw_time:
            prognosis = stop_info.get("prognosis") or {}
            raw_time = prognosis.get("departure")
        scheduled = self._parse_time(raw_time)
        if scheduled is None:
            return None
        line = self.derive_line(entry.get("category"), entry.get("number"))
        destination = entry.get("to") or ""
        cancelled = bool(entry.get("cancelled") or stop_info.get("cancelled"))
        return Departure(line=line, destination=destination, scheduled_time=scheduled, cancelled=cancelled)

    def _parse_time(self, raw_time):
        if not raw_time:
            return None
        if isinstance(raw_time, datetime):
            moment = raw_time
        else:
            text = str(raw_time).strip()
            if not text:
                return None
            moment = _parse_isoformat(text)
            if moment is None:
                return None
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=ZURICH)
        return moment

    def _fetch_departures(self, stop_name: str, timeout_seconds: float) -> list[Departure]:
        timeout = timeout_seconds if timeout_seconds is not None else DEFAULT_TIMEOUT_SECONDS
        try:
            response = httpx.get(
                self.base_url,
                params={"station": stop_name, "limit": 40},
                timeout=timeout,
            )
        except httpx.TimeoutException as exc:
            raise DataSourceError("timeout") from exc
        except httpx.HTTPError as exc:
            raise DataSourceError("request failed") from exc

        if response.status_code == 404:
            raise UnknownStopError()
        if response.status_code >= 400:
            raise DataSourceError(f"status {response.status_code}")

        try:
            payload = response.json()
        except ValueError as exc:
            raise DataSourceError("invalid response") from exc

        if not isinstance(payload, dict):
            raise DataSourceError("invalid response")

        if "station" not in payload and "stationboard" not in payload:
            raise UnknownStopError()

        # For a stop it does not know the API answers 200 with {"station": null, "stationboard": []}:
        # the keys are there but 'station' is null, so the keys alone do not prove the stop is known (CR-008).
        if "station" in payload and not payload["station"]:
            raise UnknownStopError()

        departures: list[Departure] = []
        for entry in payload.get("stationboard") or []:
            departure = self._to_departure(entry)
            if departure is not None:
                departures.append(departure)
        return departures
