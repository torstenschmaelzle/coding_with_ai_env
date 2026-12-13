"""Regression test for CR-004 — written to reproduce the bug before it was fixed."""

import pytest


@pytest.mark.trace("TST-034")
def test_tst034_unknown_stop_null_station_returns_404(monkeypatch, client):
    """TST-034: reproduces CR-004."""
    class FakeResponse:
        status_code = 200
        def json(self):
            return {"station": None, "stationboard": []}
        def raise_for_status(self):
            pass

    def fake_get(*args, **kwargs):
        return FakeResponse()

    monkeypatch.setattr("httpx.get", fake_get)
    try:
        response = client.get("/board/9999999")
    except Exception:
        response = None
    assert response is not None and response.status_code == 404 and "Unknown stop" in response.text  # bug check
