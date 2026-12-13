"""Regression test for CR-004 — written to reproduce the bug before it was fixed."""

import pytest


@pytest.mark.trace("TST-080")
def test_tst080_empty_capacity_rerenders_staff_rooms_wit(client):
    """TST-080: reproduces CR-004."""
    login = client.post("/login", data={"username": "staff1", "password": "staff1pw"})
    assert login.status_code == 200
    r = client.post("/staff/rooms", data={"name": "Delta", "capacity": "", "location": ""})
    assert r.status_code == 200 and "Capacity must be an integer between 1 and 50" in r.text  # bug check
    assert "Delta" in r.text
