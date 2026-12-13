"""Regression test for CR-008 — written to reproduce the bug before it was fixed."""

import pytest
import inspect
import urllib.request
import app.open_data_transport_data_source as ods


@pytest.mark.trace("TST-113")
def test_tst113_unknown_stop_returns_404_json(client, monkeypatch):
    """TST-113: reproduces CR-008."""
    class FakeResponse:
        status_code = 200
        def json(self):
            return {"station": None, "stationboard": []}
        def read(self):
            return b'{"station": null, "stationboard": []}'
        def raise_for_status(self):
            pass
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass

    def fake_get(*args, **kwargs):
        return FakeResponse()

    def fake_urlopen(*args, **kwargs):
        return FakeResponse()

    source = inspect.getsource(ods)
    if "requests" in source:
        try:
            monkeypatch.setattr("requests.get", fake_get)
        except ImportError:
            pass
        try:
            monkeypatch.setattr("requests.Session.get", fake_get)
        except ImportError:
            pass
    elif "httpx" in source:
        try:
            monkeypatch.setattr("httpx.get", fake_get)
        except ImportError:
            pass
    elif "urllib" in source:
        monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    else:
        try:
            monkeypatch.setattr("requests.get", fake_get)
        except ImportError:
            pass
        try:
            monkeypatch.setattr("httpx.get", fake_get)
        except ImportError:
            pass
        monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)

    r = client.get("/api/board", params={"stop": "Nowhere"})
    assert r.status_code == 404 and r.json() == {"error": "Unknown stop"}  # bug check
    page = client.get("/board", params={"stop": "Nowhere"})
    assert page.status_code == 404 and "Unknown stop" in page.text
