"""BoardPresenter: Renders the start page and the board page HTML and serialises a snapshot to JSON."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING
from pathlib import Path
from zoneinfo import ZoneInfo
from jinja2 import Environment, FileSystemLoader

if TYPE_CHECKING:
    from app.board_snapshot import BoardSnapshot


TEMPLATES_DIR = Path(__file__).parent / "templates"


TZ = ZoneInfo("Europe/Zurich")


ENV = Environment(loader=FileSystemLoader(str(TEMPLATES_DIR)), autoescape=True)


if TYPE_CHECKING:
    from app.board_snapshot import BoardSnapshot
    from app.departure import Departure


class BoardPresenter:  # trace: CLS-013
    """Renders the start page and the board page HTML and serialises a snapshot to JSON."""

    def render_start_page(self) -> str:  # trace: OP-032
        """render_start_page."""
        template = ENV.get_template("start.html")
        return template.render()

    def render_board_page(self, stop_id: str, snapshot: BoardSnapshot) -> str:  # trace: OP-027
        """render_board_page (rules: BR-002, BR-003)."""
        template = ENV.get_template("board.html")
        departures = []
        for d in snapshot.departures:
            fields = self._departure_fields(d)
            fields["platform"] = self.format_platform(d.platform)
            departures.append(fields)
        last_updated = self._last_updated(snapshot)
        return template.render(
            stop_id=stop_id,
            snapshot=snapshot,
            departures=departures,
            last_updated=last_updated,
        )

    def to_json(self, snapshot: BoardSnapshot) -> dict:  # trace: OP-028
        """to_json."""
        return {
            "stop_id": snapshot.stop_id,
            "station_name": snapshot.station_name,
            "departures": [self._departure_fields(d) for d in snapshot.departures],
            "stale": snapshot.stale,
            "last_updated": self._last_updated(snapshot),
            "error": snapshot.error,
        }

    def format_time(self, dt: datetime) -> str:  # trace: OP-029
        """format_time."""
        if dt.tzinfo is not None:
            dt = dt.astimezone(TZ)
        return dt.strftime("%H:%M")

    def format_platform(self, platform: str | None) -> str:  # trace: OP-030
        """format_platform."""
        if platform is None or platform == "":
            return "–"
        return f"Pl. {platform}"

    def _departure_fields(self, departure: Departure) -> dict:
        return {
            "line": departure.line,
            "destination": departure.destination,
            "time": self.format_time(departure.scheduled_time),
            "countdown_minutes": departure.countdown_minutes,
            "platform": departure.platform,
        }

    def _last_updated(self, snapshot: BoardSnapshot) -> str | None:
        return self.format_time(snapshot.fetched_at) if snapshot.fetched_at else None
