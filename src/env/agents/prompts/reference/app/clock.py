"""The app's only time source: tests set it with monkeypatch.setattr(clock, "now", ...)."""
from datetime import datetime


def now() -> datetime:
    return datetime.now()
