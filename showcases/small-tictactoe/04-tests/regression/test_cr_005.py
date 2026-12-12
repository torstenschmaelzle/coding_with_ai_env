"""Regression test for CR-005 — written to reproduce the bug before it was fixed."""

import pytest


@pytest.mark.trace("TST-040")
def test_tst040_malformed_json_move_returns_400(client):
    """TST-040: reproduces CR-005."""
    try:
        response = client.post("/move", content="{bad", headers={"Content-Type": "application/json"})
        status = response.status_code
    except Exception:
        status = 500
    assert status == 400  # bug check
