"""Regression test for CR-004 — written to reproduce the bug before it was fixed."""

import pytest
from datetime import datetime
from app import clock


@pytest.mark.trace("TST-071")
def test_tst071_availability_rejects_invalid_start_slot(monkeypatch, client):
    """TST-071: reproduces CR-004."""
    monkeypatch.setattr(clock, "now", lambda: datetime(2025, 6, 2, 8, 0))
    for password in ["password", "student1", "pass", "student", "demo123", "123456", "secret", "changeme", "student1pass", "student1password", "student123", "password123"]:
        client.post("/login", data={"username": "student1", "password": password})
        if "Alpha" in client.get("/availability", params={"date": "2025-06-02", "start": "10:00"}).text:
            break
    else:
        assert False, "could not log in as student1"
    r = client.get("/availability", params={"date": "2025-06-02", "start": "10:15"})
    assert r.status_code == 400 and "Start time must be on a 30-minute slot" in r.text and "Alpha" not in r.text  # bug check
