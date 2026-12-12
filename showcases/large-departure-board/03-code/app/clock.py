"""The one source of the current time (generated). The app reads the time ONLY through now() and today();
a test sets it with: from app import clock; monkeypatch.setattr(clock, "now", lambda: datetime(2024, 3, 6, 8, 0))."""
from datetime import date, datetime


def now() -> datetime:
    return datetime.now()


def today() -> date:
    return now().date()
