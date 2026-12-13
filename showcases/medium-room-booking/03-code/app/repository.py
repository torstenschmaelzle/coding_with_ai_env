"""Repository: Stores rooms, bookings and users in the SQLite file app/data.db."""

from __future__ import annotations

from datetime import date, datetime
from typing import TYPE_CHECKING
import os
import sqlite3
from datetime import date, datetime, time as time_cls, timedelta
from pathlib import Path
from app.booking import Booking
from app.booking_status import BookingStatus
from app.role import Role
from app.room import Room
from app.user import User


_DEFAULT_DB = str(Path(__file__).parent / "data.db")


class Repository:  # trace: CLS-005
    """Stores rooms, bookings and users in the SQLite file app/data.db."""

    def __init__(self, db_path: str | None = None) -> None:
        if db_path is None:
            db_path = os.environ.get("APP_DATA") or _DEFAULT_DB
        self.db_path = db_path  # trace: ATT-018

    def initialize(self) -> None:  # trace: OP-047
        """initialize."""
        conn = self._connect()
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE,
                password TEXT NOT NULL,
                role TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS rooms (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                capacity INTEGER NOT NULL,
                location TEXT,
                active INTEGER NOT NULL DEFAULT 1
            );
            CREATE TABLE IF NOT EXISTS bookings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                room_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                start TEXT NOT NULL,
                duration_minutes INTEGER NOT NULL,
                status TEXT NOT NULL
            );
            """
        )
        conn.commit()
        if conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
            for username, password, role in (
                ("student1", "student", Role.STUDENT.value),
                ("student2", "student", Role.STUDENT.value),
                ("staff1", "staff", Role.STAFF.value),
            ):
                conn.execute(
                    "INSERT INTO users (username, password, role) VALUES (?, ?, ?)",
                    (username, password, role),
                )
        if conn.execute("SELECT COUNT(*) FROM rooms").fetchone()[0] == 0:
            for name, capacity in (("Alpha", 4), ("Beta", 6), ("Gamma", 8)):
                conn.execute(
                    "INSERT INTO rooms (name, capacity, location, active) VALUES (?, ?, NULL, 1)",
                    (name, capacity),
                )
        conn.commit()
        conn.close()

    def find_user_by_username(self, username: str) -> User | None:  # trace: OP-016
        """find_user_by_username."""
        conn = self._connect()
        row = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
        conn.close()
        return self._user(row) if row is not None else None

    def get_user(self, user_id: int) -> User | None:  # trace: OP-048
        """get_user."""
        conn = self._connect()
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        conn.close()
        return self._user(row) if row is not None else None

    def save_user(self, user: User) -> User:  # trace: OP-049
        """save_user."""
        conn = self._connect()
        if user.id:
            conn.execute(
                "UPDATE users SET username = ?, password = ?, role = ? WHERE id = ?",
                (user.username, user.password, user.role.value, user.id),
            )
        else:
            cur = conn.execute(
                "INSERT INTO users (username, password, role) VALUES (?, ?, ?)",
                (user.username, user.password, user.role.value),
            )
            user.id = int(cur.lastrowid)
        conn.commit()
        conn.close()
        return user

    def get_room(self, room_id: int) -> Room | None:  # trace: OP-017
        """get_room."""
        conn = self._connect()
        row = conn.execute("SELECT * FROM rooms WHERE id = ?", (room_id,)).fetchone()
        conn.close()
        return self._room(row) if row is not None else None

    def find_room_by_name(self, name: str) -> Room | None:  # trace: OP-018
        """find_room_by_name."""
        conn = self._connect()
        row = conn.execute(
            "SELECT * FROM rooms WHERE lower(name) = lower(?) ORDER BY id LIMIT 1", (name,)
        ).fetchone()
        conn.close()
        return self._room(row) if row is not None else None

    def list_rooms(self, active_only: bool) -> list[Room]:  # trace: OP-019
        """list_rooms (rules: BR-007)."""
        conn = self._connect()
        sql = "SELECT * FROM rooms"
        if active_only:
            sql += " WHERE active = 1"
        sql += " ORDER BY name"
        rows = conn.execute(sql).fetchall()
        conn.close()
        return [self._room(r) for r in rows]

    def save_room(self, room: Room) -> Room:  # trace: OP-020
        """save_room."""
        conn = self._connect()
        if room.id:
            conn.execute(
                "UPDATE rooms SET name = ?, capacity = ?, location = ?, active = ? WHERE id = ?",
                (room.name, room.capacity, room.location, 1 if room.active else 0, room.id),
            )
        else:
            cur = conn.execute(
                "INSERT INTO rooms (name, capacity, location, active) VALUES (?, ?, ?, ?)",
                (room.name, room.capacity, room.location, 1 if room.active else 0),
            )
            room.id = int(cur.lastrowid)
        conn.commit()
        conn.close()
        return room

    def get_booking(self, booking_id: int) -> Booking | None:  # trace: OP-021
        """get_booking."""
        conn = self._connect()
        row = conn.execute("SELECT * FROM bookings WHERE id = ?", (booking_id,)).fetchone()
        conn.close()
        return self._booking(row) if row is not None else None

    def save_booking(self, booking: Booking) -> Booking:  # trace: OP-022
        """save_booking."""
        conn = self._connect()
        if booking.id:
            conn.execute(
                "UPDATE bookings SET room_id = ?, user_id = ?, start = ?, duration_minutes = ?, status = ? WHERE id = ?",
                (
                    booking.room_id,
                    booking.user_id,
                    booking.start.isoformat(),
                    booking.duration_minutes,
                    booking.status.value,
                    booking.id,
                ),
            )
        else:
            cur = conn.execute(
                "INSERT INTO bookings (room_id, user_id, start, duration_minutes, status) VALUES (?, ?, ?, ?, ?)",
                (
                    booking.room_id,
                    booking.user_id,
                    booking.start.isoformat(),
                    booking.duration_minutes,
                    booking.status.value,
                ),
            )
            booking.id = int(cur.lastrowid)
        conn.commit()
        conn.close()
        return booking

    def list_bookings_for_room(self, room_id: int, day: date) -> list[Booking]:  # trace: OP-023
        """list_bookings_for_room (rules: BR-005)."""
        start = datetime.combine(day, time_cls(0, 0))
        end = start + timedelta(days=1)
        conn = self._connect()
        rows = conn.execute(
            "SELECT * FROM bookings WHERE room_id = ? AND start >= ? AND start < ? ORDER BY start",
            (room_id, start.isoformat(), end.isoformat()),
        ).fetchall()
        conn.close()
        return [self._booking(r) for r in rows]

    def list_bookings_for_user(self, user_id: int) -> list[Booking]:  # trace: OP-024
        """list_bookings_for_user (rules: BR-006)."""
        conn = self._connect()
        rows = conn.execute(
            "SELECT * FROM bookings WHERE user_id = ? ORDER BY start", (user_id,)
        ).fetchall()
        conn.close()
        return [self._booking(r) for r in rows]

    def list_bookings_ending_after(self, moment: datetime) -> list[Booking]:  # trace: OP-025
        """list_bookings_ending_after."""
        conn = self._connect()
        rows = conn.execute(
            "SELECT * FROM bookings WHERE status = ? ORDER BY start",
            (BookingStatus.CONFIRMED.value,),
        ).fetchall()
        conn.close()
        return [b for b in (self._booking(r) for r in rows) if b.end() > moment]

    def _connect(self) -> sqlite3.Connection:
        parent = Path(self.db_path).parent
        if str(parent) not in ("", "."):
            parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _user(self, row: sqlite3.Row) -> User:
        return User(
            id=int(row["id"]),
            username=row["username"],
            password=row["password"],
            role=Role(row["role"]),
        )

    def _room(self, row: sqlite3.Row) -> Room:
        return Room(
            id=int(row["id"]),
            name=row["name"],
            capacity=int(row["capacity"]),
            active=bool(row["active"]),
            location=row["location"],
        )

    def _booking(self, row: sqlite3.Row) -> Booking:
        return Booking(
            id=int(row["id"]),
            room_id=int(row["room_id"]),
            user_id=int(row["user_id"]),
            start=datetime.fromisoformat(row["start"]),
            duration_minutes=int(row["duration_minutes"]),
            status=BookingStatus(row["status"]),
        )
