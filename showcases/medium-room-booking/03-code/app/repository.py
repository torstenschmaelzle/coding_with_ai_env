"""Repository: SQLite data access for accounts, sessions, rooms and bookings."""

from __future__ import annotations

from datetime import date, datetime
from typing import TYPE_CHECKING
import os
import sqlite3
from app.account import Account
from app.room import Room
from app.booking import Booking
from app.session import Session
from app.role import Role
from app.room_status import RoomStatus
from app.booking_status import BookingStatus

if TYPE_CHECKING:
    from app.account import Account
    from app.room import Room
    from app.booking import Booking
    from app.session import Session
    from app.role import Role
    from app.room_status import RoomStatus
    from app.booking_status import BookingStatus


if TYPE_CHECKING:
    pass


def _account(row):
    return Account(id=row["id"], username=row["username"], password_hash=row["password_hash"], role=Role(row["role"]))


def _room(row):
    return Room(id=row["id"], name=row["name"], capacity=row["capacity"], location=row["location"], description=row["description"], status=RoomStatus(row["status"]))


def _booking(row):
    return Booking(id=row["id"], account_id=row["account_id"], room_id=row["room_id"], start=datetime.fromisoformat(row["start"]), end=datetime.fromisoformat(row["end"]), status=BookingStatus(row["status"]))


class Repository:  # trace: CLS-005
    """SQLite data access for accounts, sessions, rooms and bookings."""

    def find_account_by_username_ci(self, username: str) -> Account | None:  # trace: OP-058
        """find_account_by_username_ci (rules: BR-013)."""
        rows = self._query("SELECT * FROM accounts WHERE lower(username)=lower(?)", (username,))
        return _account(rows[0]) if rows else None

    def create_account(self, username: str, password_hash: str, role: Role) -> Account:  # trace: OP-018
        """create_account."""
        new_id = self._execute("INSERT INTO accounts (username, password_hash, role) VALUES (?,?,?)", (username, password_hash, role.value))
        return self.find_account_by_id(new_id)

    def find_account_by_id(self, account_id: int) -> Account | None:  # trace: OP-019
        """find_account_by_id."""
        rows = self._query("SELECT * FROM accounts WHERE id=?", (account_id,))
        return _account(rows[0]) if rows else None

    def create_session(self, session_id: str, account_id: int | None) -> Session:  # trace: OP-020
        """create_session."""
        from app import clock
        now = clock.now()
        self._execute("INSERT INTO sessions (session_id, account_id, created_at) VALUES (?,?,?)", (session_id, account_id, now.isoformat()))
        return Session(session_id=session_id, account_id=account_id, created_at=now)

    def find_account_by_session(self, session_id: str) -> Account | None:  # trace: OP-021
        """find_account_by_session."""
        rows = self._query("SELECT a.* FROM accounts a JOIN sessions s ON a.id=s.account_id WHERE s.session_id=?", (session_id,))
        return _account(rows[0]) if rows else None

    def delete_session(self, session_id: str) -> None:  # trace: OP-022
        """delete_session."""
        self._execute("DELETE FROM sessions WHERE session_id=?", (session_id,))

    def list_rooms(self, include_inactive: bool) -> list[Room]:  # trace: OP-023
        """list_rooms."""
        if include_inactive:
            rows = self._query("SELECT * FROM rooms ORDER BY id")
        else:
            rows = self._query("SELECT * FROM rooms WHERE status='active' ORDER BY id")
        return [_room(r) for r in rows]

    def find_room_by_id(self, room_id: int) -> Room | None:  # trace: OP-024
        """find_room_by_id."""
        rows = self._query("SELECT * FROM rooms WHERE id=?", (room_id,))
        return _room(rows[0]) if rows else None

    def find_room_by_name_ci(self, name: str) -> Room | None:  # trace: OP-059
        """find_room_by_name_ci (rules: BR-012)."""
        rows = self._query("SELECT * FROM rooms WHERE lower(name)=lower(?)", (name,))
        return _room(rows[0]) if rows else None

    def create_room(self, name: str, capacity: int, location: str, description: str, status: RoomStatus) -> Room:  # trace: OP-026
        """create_room."""
        new_id = self._execute("INSERT INTO rooms (name, capacity, location, description, status) VALUES (?,?,?,?,?)", (name, capacity, location, description, status.value))
        return self.find_room_by_id(new_id)

    def update_room(self, room_id: int, name: str, capacity: int, location: str, description: str, status: RoomStatus) -> Room:  # trace: OP-027
        """update_room."""
        self._execute("UPDATE rooms SET name=?, capacity=?, location=?, description=?, status=? WHERE id=?", (name, capacity, location, description, status.value, room_id))
        return self.find_room_by_id(room_id)

    def list_active_bookings_for_account(self, account_id: int) -> list[Booking]:  # trace: OP-028
        """list_active_bookings_for_account (rules: BR-006)."""
        rows = self._query("SELECT * FROM bookings WHERE account_id=? AND status='active'", (account_id,))
        return [_booking(r) for r in rows]

    def list_active_bookings_for_room(self, room_id: int) -> list[Booking]:  # trace: OP-029
        """list_active_bookings_for_room (rules: BR-007)."""
        rows = self._query("SELECT * FROM bookings WHERE room_id=? AND status='active'", (room_id,))
        return [_booking(r) for r in rows]

    def list_bookings_for_account(self, account_id: int) -> list[Booking]:  # trace: OP-030
        """list_bookings_for_account."""
        rows = self._query("SELECT * FROM bookings WHERE account_id=? ORDER BY start", (account_id,))
        return [_booking(r) for r in rows]

    def list_all_bookings(self) -> list[Booking]:  # trace: OP-031
        """list_all_bookings."""
        rows = self._query("SELECT * FROM bookings ORDER BY start")
        return [_booking(r) for r in rows]

    def create_booking(self, account_id: int, room_id: int, start: datetime, end: datetime) -> Booking:  # trace: OP-032
        """create_booking."""
        new_id = self._execute("INSERT INTO bookings (account_id, room_id, start, end, status) VALUES (?,?,?,?,?)", (account_id, room_id, start.isoformat(), end.isoformat(), "active"))
        return self.find_booking_by_id(new_id)

    def find_booking_by_id(self, booking_id: int) -> Booking | None:  # trace: OP-033
        """find_booking_by_id."""
        rows = self._query("SELECT * FROM bookings WHERE id=?", (booking_id,))
        return _booking(rows[0]) if rows else None

    def update_booking_status(self, booking_id: int, status: BookingStatus) -> Booking:  # trace: OP-034
        """update_booking_status."""
        self._execute("UPDATE bookings SET status=? WHERE id=?", (status.value, booking_id))
        return self.find_booking_by_id(booking_id)

    def count_active_bookings_on_date(self, account_id: int, date: date) -> int:  # trace: OP-035
        """count_active_bookings_on_date (rules: BR-008)."""
        rows = self._query("SELECT COUNT(*) as c FROM bookings WHERE account_id=? AND status='active' AND substr(start,1,10)=?", (account_id, date.isoformat()))
        return rows[0]["c"]

    def set_flash(self, session_id: str, message: str) -> None:  # trace: OP-070
        """set_flash."""
        self._execute("UPDATE sessions SET flash=? WHERE session_id=?", (message, session_id))

    def take_flash(self, session_id: str) -> str | None:  # trace: OP-071
        """take_flash."""
        rows = self._query("SELECT flash FROM sessions WHERE session_id=?", (session_id,))
        if not rows:
            return None
        message = rows[0]["flash"]
        self._execute("UPDATE sessions SET flash=NULL WHERE session_id=?", (session_id,))
        return message

    def __init__(self) -> None:
        self.path = os.environ.get("APP_DATA", "data.db")
        self._init_db()

    def _conn(self):
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self):
        conn = self._conn()
        try:
            conn.executescript("""
            CREATE TABLE IF NOT EXISTS accounts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS sessions (
                session_id TEXT PRIMARY KEY,
                account_id INTEGER,
                created_at TEXT NOT NULL,
                flash TEXT
            );
            CREATE TABLE IF NOT EXISTS rooms (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                capacity INTEGER NOT NULL,
                location TEXT NOT NULL,
                description TEXT NOT NULL,
                status TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS bookings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                account_id INTEGER NOT NULL,
                room_id INTEGER NOT NULL,
                start TEXT NOT NULL,
                end TEXT NOT NULL,
                status TEXT NOT NULL
            );
            """)
            cols = [r["name"] for r in conn.execute("PRAGMA table_info(sessions)").fetchall()]
            if "flash" not in cols:
                conn.execute("ALTER TABLE sessions ADD COLUMN flash TEXT")
            info = conn.execute("PRAGMA table_info(sessions)").fetchall()
            for r in info:
                if r["name"] == "account_id" and r["notnull"]:
                    conn.executescript("""
                    ALTER TABLE sessions RENAME TO sessions_old;
                    CREATE TABLE sessions (session_id TEXT PRIMARY KEY, account_id INTEGER, created_at TEXT NOT NULL, flash TEXT);
                    INSERT INTO sessions (session_id, account_id, created_at, flash) SELECT session_id, account_id, created_at, NULL FROM sessions_old;
                    DROP TABLE sessions_old;
                    """)
                    break
            conn.commit()
        finally:
            conn.close()

    def _execute(self, sql, params=()):
        conn = self._conn()
        try:
            cur = conn.execute(sql, params)
            conn.commit()
            return cur.lastrowid
        finally:
            conn.close()

    def _query(self, sql, params=()):
        conn = self._conn()
        try:
            return conn.execute(sql, params).fetchall()
        finally:
            conn.close()
