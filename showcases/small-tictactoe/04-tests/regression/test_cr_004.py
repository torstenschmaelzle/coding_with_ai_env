"""Regression test for CR-004 — written to reproduce the bug before it was fixed."""

import pytest


@pytest.mark.trace("TST-040")
def test_tst040_test_non_canonical_cell_rejected(client):
    """TST-040: reproduces CR-004."""
    for bad in ["+4", " 4", "٤"]:
        client.post("/new")
        r = client.post("/move", data={"cell": bad})
        assert r.status_code == 200
        assert "Invalid cell" in r.text and "Turn: X" in r.text  # bug check
