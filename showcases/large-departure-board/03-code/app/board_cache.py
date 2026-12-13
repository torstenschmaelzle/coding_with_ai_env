"""BoardCache: In-memory per-stop cache with a 20 s TTL and the last successful snapshot per stop."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.board_snapshot import BoardSnapshot


DEFAULT_TTL = 20.0


class BoardCache:  # trace: CLS-006
    """In-memory per-stop cache with a 20 s TTL and the last successful snapshot per stop."""

    def __init__(self, entries: list[BoardSnapshot] | None = None, ttl_seconds: float | None = None) -> None:
        self.entries = entries if entries is not None else []  # trace: ATT-016
        self.ttl_seconds = ttl_seconds if ttl_seconds is not None else DEFAULT_TTL  # trace: ATT-017

    def get(self, stop_id: str, now: datetime) -> BoardSnapshot | None:  # trace: OP-006
        """get (rules: BR-004)."""
        candidates = [e for e in self.entries if e.stop_id == stop_id and e.fetched_at is not None]
        if not candidates:
            return None
        latest = max(candidates, key=lambda e: e.fetched_at)
        if (now - latest.fetched_at).total_seconds() < self.ttl_seconds:
            return latest
        return None

    def put(self, stop_id: str, snapshot: BoardSnapshot, now: datetime) -> None:  # trace: OP-007
        """put (rules: BR-004)."""
        snapshot.fetched_at = now
        self.entries = [e for e in self.entries if e.stop_id != stop_id]
        self.entries.append(snapshot)

    def get_last_success(self, stop_id: str) -> BoardSnapshot | None:  # trace: OP-008
        """get_last_success (rules: BR-006)."""
        candidates = [e for e in self.entries if e.stop_id == stop_id and e.error is None and e.fetched_at is not None]
        if not candidates:
            return None
        return max(candidates, key=lambda e: e.fetched_at)
