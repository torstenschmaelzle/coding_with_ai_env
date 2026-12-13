"""BookingRepository: Stores bookings in the SQLite database and answers the overlap, limit and listing queries."""

from __future__ import annotations

from datetime import date, datetime, time
from typing import TYPE_CHECKING
from datetime import date, time
from app.booking import Booking
from app.booking_status import BookingStatus
from app.web.db import connect


def _row_to_booking(row) -> Booking:
    return Booking(
        id=row["id"],
        date=date.fromisoformat(row["date"]),
        start_time=time.fromisoformat(row["start_time"]),
        end_time=time.fromisoformat(row["end_time"]),
        status=BookingStatus(row["status"]),
        student_username=row["student_username"],
        room_id=row["room_id"],
    )


class BookingRepository:  # trace: CLS-015
    """Stores bookings in the SQLite database and answers the overlap, limit and listing queries."""

    def find_active_overlapping(self, room_id: int, date: date, start_time: time, end_time: time) -> list[Booking]:  # trace: OP-049
        """find_active_overlapping (rules: BR-004)."""
        conn = connect()
        rows = conn.execute(
            "SELECT * FROM bookings WHERE room_id = ? AND date = ? AND status = 'active' AND start_time < ? AND end_time > ?",
            (room_id, date.isoformat(), end_time.isoformat(), start_time.isoformat()),
        ).fetchall()
        conn.close()
        return [_row_to_booking(r) for r in rows]

    def find_active_by_student(self, username: str) -> list[Booking]:  # trace: OP-072
        """find_active_by_student (rules: BR-005)."""
        conn = connect()
        rows = conn.execute(
            "SELECT * FROM bookings WHERE student_username = ? AND status = 'active'",
            (username,),
        ).fetchall()
        conn.close()
        return [_row_to_booking(r) for r in rows]

    def find_active_future_by_student(self, username: str, now: datetime) -> list[Booking]:  # trace: OP-112
        """find_active_future_by_student (rules: BR-011)."""
        conn = connect()
        rows = conn.execute(
            "SELECT * FROM bookings WHERE student_username = ? AND status = 'active'",
            (username,),
        ).fetchall()
        conn.close()
        out = []
        for r in rows:
            b = _row_to_booking(r)
            if datetime.combine(b.date, b.end_time) > now:
                out.append(b)
        return out

    def find_future_bookings(self, now: datetime) -> list[Booking]:  # trace: OP-073
        """find_future_bookings (rules: BR-011)."""
        conn = connect()
        rows = conn.execute("SELECT * FROM bookings").fetchall()
        conn.close()
        out = []
        for r in rows:
            b = _row_to_booking(r)
            if datetime.combine(b.date, b.end_time) > now:
                out.append(b)
        return out

    def find_by_id(self, booking_id: int) -> Booking | None:  # trace: OP-074
        """find_by_id."""
        conn = connect()
        row = conn.execute("SELECT * FROM bookings WHERE id = ?", (booking_id,)).fetchone()
        conn.close()
        return _row_to_booking(row) if row else None

    def save(self, booking: Booking) -> Booking:  # trace: OP-075
        """save."""
        conn = connect()
        cur = conn.execute(
            "INSERT INTO bookings (date, start_time, end_time, status, student_username, room_id) VALUES (?, ?, ?, ?, ?, ?)",
            (
                booking.date.isoformat(),
                booking.start_time.isoformat(),
                booking.end_time.isoformat(),
                booking.status.value,
                booking.student_username,
                booking.room_id,
            ),
        )
        conn.commit()
        booking.id = cur.lastrowid
        conn.close()
        return booking

    def update(self, booking: Booking) -> Booking:  # trace: OP-076
        """update."""
        conn = connect()
        conn.execute(
            "UPDATE bookings SET date = ?, start_time = ?, end_time = ?, status = ?, student_username = ?, room_id = ? WHERE id = ?",
            (
                booking.date.isoformat(),
                booking.start_time.isoformat(),
                booking.end_time.isoformat(),
                booking.status.value,
                booking.student_username,
                booking.room_id,
                booking.id,
            ),
        )
        conn.commit()
        conn.close()
        return booking
