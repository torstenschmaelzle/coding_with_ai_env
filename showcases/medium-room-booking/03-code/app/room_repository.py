"""RoomRepository: Stores rooms in the SQLite database and answers the room queries of the services."""

from __future__ import annotations

from typing import TYPE_CHECKING
from app.room import Room
from app.web.db import connect


def _row_to_room(row) -> Room:
    return Room(
        id=row["id"],
        name=row["name"],
        capacity=row["capacity"],
        active=bool(row["active"]),
        location=row["location"],
    )


class RoomRepository:  # trace: CLS-014
    """Stores rooms in the SQLite database and answers the room queries of the services."""

    def find_all(self) -> list[Room]:  # trace: OP-067
        """find_all."""
        conn = connect()
        rows = conn.execute("SELECT * FROM rooms ORDER BY name").fetchall()
        conn.close()
        return [_row_to_room(r) for r in rows]

    def find_active_ordered_by_name(self) -> list[Room]:  # trace: OP-104
        """find_active_ordered_by_name (rules: BR-009)."""
        conn = connect()
        rows = conn.execute("SELECT * FROM rooms WHERE active = 1 ORDER BY name").fetchall()
        conn.close()
        return [_row_to_room(r) for r in rows]

    def find_by_name_ci(self, name: str) -> Room | None:  # trace: OP-101
        """find_by_name_ci (rules: BR-008)."""
        conn = connect()
        row = conn.execute("SELECT * FROM rooms WHERE lower(name) = lower(?) LIMIT 1", (name,)).fetchone()
        conn.close()
        return _row_to_room(row) if row else None

    def find_by_id(self, room_id: int) -> Room | None:  # trace: OP-069
        """find_by_id."""
        conn = connect()
        row = conn.execute("SELECT * FROM rooms WHERE id = ?", (room_id,)).fetchone()
        conn.close()
        return _row_to_room(row) if row else None

    def save(self, room: Room) -> Room:  # trace: OP-070
        """save."""
        conn = connect()
        cur = conn.execute(
            "INSERT INTO rooms (name, capacity, location, active) VALUES (?, ?, ?, ?)",
            (room.name, room.capacity, room.location, 1 if room.active else 0),
        )
        conn.commit()
        room.id = cur.lastrowid
        conn.close()
        return room

    def update(self, room: Room) -> Room:  # trace: OP-071
        """update."""
        conn = connect()
        conn.execute(
            "UPDATE rooms SET name = ?, capacity = ?, location = ?, active = ? WHERE id = ?",
            (room.name, room.capacity, room.location, 1 if room.active else 0, room.id),
        )
        conn.commit()
        conn.close()
        return room
