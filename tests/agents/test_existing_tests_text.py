"""A change rewrites some test modules; the TestAgent sees how the ones that stay set the app up (ADR 0014)."""
import pytest

from env.agents.test import existing_tests_text

KEPT = '''"""Tests of REQ-011."""
import pytest
from app.main import app
from app.fake_transport_client import FakeTransportClient


@pytest.mark.trace("TST-030")
def test_tst030_unknown_stop(client):
    controller = next(r for r in app.routes if r.path == "/board/{stop_id}").endpoint.__self__
    controller.service.client = FakeTransportClient(unknown={"9999999"})
    assert client.get("/board/9999999").status_code == 404


@pytest.mark.trace("TST-031")
def test_tst031_second(client):
    assert True
'''


@pytest.mark.req("ENV-31", "ENV-62")
def test_the_kept_modules_show_their_imports_and_first_test(tmp_path):
    """Departure board rerun 2026-12-12 (CR-005): rewritten modules imported a `fake_client` that never existed,
    while the kept modules reached the controller through the route; the TestAgent never saw them."""
    (tmp_path / "test_req_011.py").write_text(KEPT)
    (tmp_path / "test_req_003.py").write_text(KEPT.replace("REQ-011", "REQ-003"))
    text = existing_tests_text(tmp_path, {"test_req_003.py"})
    assert "# test_req_011.py" in text and "test_req_003.py" not in text, "a module being rewritten is not an example"
    assert "from app.fake_transport_client import FakeTransportClient" in text
    assert "endpoint.__self__" in text and '@pytest.mark.trace("TST-030")' in text
    assert "test_tst031_second" not in text, "one test per module shows the setup"


@pytest.mark.req("ENV-31")
def test_the_examples_stop_at_the_limit(tmp_path):
    for n in range(10):
        (tmp_path / f"test_req_{n:03d}.py").write_text(KEPT)
    assert existing_tests_text(tmp_path, set(), limit=1200).count("# test_req_") == 2
    assert existing_tests_text(tmp_path / "missing", set()) == ""
