"""Spec D1: before a repair the system re-runs a failing test with locals and the HTTP requests it made, and hands
the agent that evidence with the head of the traceback kept (room booking 2026-12-05: the cut-off output hid the
message the page showed, and four rounds "fixed" a correct message)."""

from pathlib import Path

import pytest

from env.agents.test import CONFTEST
from env.testing.evidence import clip_middle, evidence_pack, failure_site

APP = '''from fastapi import FastAPI, Form
from fastapi.responses import JSONResponse

app = FastAPI()


@app.post("/items")
def add(name: str = Form("")):
    if not name:
        return JSONResponse({"detail": "boom"}, status_code=500)
    return {"ok": True}
'''

FAILING = '''def test_tst001_add_item(client):
    limit = 3
    r = client.post("/items", data={"name": ""})
    assert r.status_code == 200
'''

HANGING = '''import time


def test_tst002_slow():
    time.sleep(5)
    assert False
'''


def project(tmp_path: Path, test: str) -> Path:
    (tmp_path / "03-code" / "app").mkdir(parents=True)
    (tmp_path / "03-code" / "app" / "__init__.py").write_text("")
    (tmp_path / "03-code" / "app" / "main.py").write_text(APP)
    (tmp_path / "04-tests").mkdir()
    (tmp_path / "04-tests" / "conftest.py").write_text(CONFTEST)
    (tmp_path / "04-tests" / "test_req_001.py").write_text(test)
    return tmp_path


def group(tst: str) -> dict:
    return {"key": "04-tests/test_req_001.py", "rid": "REQ-001", "tests": [tst], "count": 1,
            "failure": f"{tst} — x (failed):\nE   assert 500 == 200", "output": f"{tst} — x (failed):\nE   assert 500 == 200"}


@pytest.mark.req("ENV-42")
def test_failure_site_prefers_app_frame():
    msg = ('04-tests/test_req_001.py:12: in test_x\n    svc.book(...)\n'
           '03-code/app/booking_service.py:40: in book\n    raise ValueError("past")\nE   ValueError: past')
    assert failure_site(msg) == "ValueError at 03-code/app/booking_service.py:40"


@pytest.mark.req("ENV-42")
def test_failure_site_falls_back_to_test_frame_and_type():
    assert failure_site("04-tests/test_req_001.py:7: AssertionError\nE   assert 1 == 2") == \
        "AssertionError at 04-tests/test_req_001.py:7"
    assert failure_site("E   KeyError: 'x'") == "KeyError"


@pytest.mark.req("ENV-42")
def test_clip_middle_keeps_head_and_tail():
    out = clip_middle("H" * 3000 + "T" * 3000, 1000)
    assert out.startswith("H" * 600) and out.endswith("T" * 400) and "(cut)" in out
    assert clip_middle("short", 1000) == "short"


@pytest.mark.req("ENV-42")
def test_pack_contains_http_log_and_locals(tmp_path):
    root = project(tmp_path, FAILING)
    g = evidence_pack(root, [group("TST-001")])[0]
    assert g["key"] == "04-tests/test_req_001.py", "group keys stay: the ratchet compares them"
    assert "POST /items" in g["evidence"] and "→ 500" in g["evidence"]
    assert "limit" in g["evidence"], "locals of the failing test are shown"
    assert len(g["evidence"]) <= 4000


@pytest.mark.req("ENV-42")
def test_pack_survives_a_hanging_test(tmp_path):
    root = project(tmp_path, HANGING)
    assert "timed out" in evidence_pack(root, [group("TST-002")], timeout=1)[0]["evidence"]


@pytest.mark.req("ENV-42")
def test_evidence_keeps_app_frames_of_a_server_exception(tmp_path):
    """Review 2026-12-11: the junit message (3000 characters) was filled by starlette/anyio frames; the frame in
    03-code that raised was never in the pack."""
    root = project(tmp_path, '''def test_tst003_book(client):
    r = client.post("/book")
    assert r.status_code == 200
''')
    (root / "03-code/app/svc.py").write_text("def book(n):\n    raise ValueError('room is gone: ' + str(n))\n")
    (root / "03-code/app/main.py").write_text(APP + '''

from app import svc


@app.post("/book")
def book():
    return svc.book(7)
''')
    [g] = evidence_pack(root, [group("TST-003")], budget=4000)
    assert "app/svc.py" in g["evidence"] and "room is gone" in g["evidence"]
