"""SQLite helper: connection, schema creation and seed data."""

import hashlib
import os
import sqlite3


def _db_path() -> str:
    return os.environ.get("APP_DATA", "data.db")


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(_db_path())
    conn.row_factory = sqlite3.Row
    return conn


def hash_password(password: str) -> str:
    return hashlib.sha256(password.encode()).hexdigest()


def init_db() -> None:
    conn = connect()
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            username TEXT PRIMARY KEY,
            password_hash TEXT NOT NULL,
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
            date TEXT NOT NULL,
            start_time TEXT NOT NULL,
            end_time TEXT NOT NULL,
            status TEXT NOT NULL,
            student_username TEXT NOT NULL,
            room_id INTEGER NOT NULL
        );
        """
    )
    for username, password, role in [
        ("student1", "student1pw", "student"),
        ("student2", "student2pw", "student"),
        ("staff1", "staff1pw", "staff"),
    ]:
        conn.execute(
            "INSERT OR IGNORE INTO users (username, password_hash, role) VALUES (?, ?, ?)",
            (username, hash_password(password), role),
        )
    if conn.execute("SELECT COUNT(*) FROM rooms").fetchone()[0] == 0:
        conn.executemany(
            "INSERT INTO rooms (name, capacity, location, active) VALUES (?, ?, ?, 1)",
            [("Alpha", 4, "Library"), ("Beta", 6, "Building B"), ("Gamma", 8, "Building C")],
        )
    conn.commit()
    conn.close()
