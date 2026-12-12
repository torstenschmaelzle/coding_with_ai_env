"""DepartureRepository: Reads and writes the last successful departure list per stop id in the JSON file given by DEPARTURES_FILE."""

from __future__ import annotations

from typing import TYPE_CHECKING
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from app.departure import Departure

if TYPE_CHECKING:
    from app.departure import Departure


def _parse_dt(s: str) -> datetime:
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _to_iso(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat()


class DepartureRepository:  # trace: CLS-015
    """Reads and writes the last successful departure list per stop id in the JSON file given by DEPARTURES_FILE."""

    def __init__(self, file_path: str | None = None) -> None:
        if file_path is None:
            file_path = os.environ.get("DEPARTURES_FILE", str(Path(__file__).parent / "data" / "departures.json"))
        self.file_path = file_path  # trace: ATT-045
        Path(self.file_path).parent.mkdir(parents=True, exist_ok=True)

    def load(self, stop_id: str) -> list[Departure]:  # trace: OP-023
        """load (rules: BR-004)."""
        data = self._read()
        if stop_id not in data:
            return []
        deps = []
        for item in data[stop_id]:
            deps.append(Departure(
                line=item["line"],
                destination=item["destination"],
                expected_time=_parse_dt(item["expected_time"]),
                scheduled_time=_parse_dt(item["scheduled_time"]),
                delay_minutes=item.get("delay_minutes", 0),
                platform=item.get("platform", ""),
                category=item.get("category", ""),
                countdown_minutes=item.get("countdown_minutes", 0),
            ))
        return deps

    def save(self, stop_id: str, departures: list[Departure]) -> None:  # trace: OP-024
        """save (rules: BR-004)."""
        data = self._read()
        data[stop_id] = [
            {
                "line": d.line,
                "destination": d.destination,
                "expected_time": _to_iso(d.expected_time),
                "scheduled_time": _to_iso(d.scheduled_time),
                "delay_minutes": d.delay_minutes,
                "platform": d.platform,
                "category": d.category,
                "countdown_minutes": d.countdown_minutes,
            }
            for d in departures
        ]
        self._write(data)

    def _read(self) -> dict:
        try:
            with open(self.file_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except (FileNotFoundError, json.JSONDecodeError):
            return {}

    def _write(self, data: dict) -> None:
        with open(self.file_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)

    def _has_cache(self, stop_id: str) -> bool:
        return stop_id in self._read()
