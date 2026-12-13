"""Regression test for CR-004 — written to reproduce the bug before it was fixed."""

import pytest


@pytest.mark.trace("TST-033")
def test_tst033_move_after_game_over_reports_game_over(client):
    """TST-033: reproduces CR-004."""
    for cell in ["4", "0", "3", "1", "8", "2"]:
        r = client.post("/move", data={"cell": cell})
        assert r.status_code == 200
    assert "O wins" in r.text
    r = client.post("/move", data={"cell": "abc"})
    assert "The game is over" in r.text  # bug check
