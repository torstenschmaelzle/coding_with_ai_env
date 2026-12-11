"""Spec D4: a seeded fault that survives gets a test written for it, and the system keeps that test only when it
passes on the real code and fails with the fault applied — proven, not claimed."""

from pathlib import Path

import pytest

from env.testing.kill import survivors, verify_kill
from env.testing.mutants import Fault, apply_fault, faults_for

CODE = '''def ok(n):  # trace: OP-001
    return n <= 4
'''

GOOD = '''import pytest
from app.rules import ok


def test_tst900_limit():
    assert ok(4) is True
'''

WEAK = GOOD.replace("ok(4)", "ok(1)")
WRONG = GOOD.replace("ok(4) is True", "ok(5) is True")
SLOW = '''import time
from app.rules import ok


def test_tst900_limit():
    while ok(4):
        time.sleep(0.05)
'''


def project(tmp_path: Path) -> Path:
    (tmp_path / "03-code/app").mkdir(parents=True)
    (tmp_path / "03-code/app/__init__.py").write_text("")
    (tmp_path / "03-code/app/rules.py").write_text(CODE)
    (tmp_path / "04-tests").mkdir()
    (tmp_path / "04-tests/test_req_001.py").write_text("def test_tst001_x():\n    assert True\n")
    return tmp_path


def flip(root: Path) -> Fault:
    f = next(f for f in faults_for(root / "03-code", ["OP-001"], 10) if f.kind == "compare")
    assert "<" in apply_fault(CODE, f) and "<=" not in apply_fault(CODE, f)
    return f


@pytest.mark.req("ENV-44")
def test_verify_kill_accepts_test_that_fails_only_on_fault(tmp_path):
    root = project(tmp_path)
    assert verify_kill(root, flip(root), "test_req_001.py", "test_tst900_limit", GOOD) == (True, "")
    assert (root / "04-tests/test_req_001.py").read_text().startswith("def test_tst001_x"), "checked in a copy"


@pytest.mark.req("ENV-44")
def test_verify_kill_refuses_test_that_passes_on_fault_or_fails_on_code(tmp_path):
    root = project(tmp_path)
    ok, why = verify_kill(root, flip(root), "test_req_001.py", "test_tst900_limit", WEAK)
    assert not ok and "passes with the fault" in why
    ok, why = verify_kill(root, flip(root), "test_req_001.py", "test_tst900_limit", WRONG)
    assert not ok and "fails on the real code" in why


@pytest.mark.req("ENV-44")
def test_a_timeout_is_not_a_kill(tmp_path):
    root = project(tmp_path)
    ok, why = verify_kill(root, flip(root), "test_req_001.py", "test_tst900_limit", SLOW, timeout=2)
    assert not ok and "timed out" in why


def _f(kind: str, line: int) -> dict:
    return {"label": f"{kind}@{line}", "caught": False,
            "fault": {"file": "app/x.py", "op": "OP-001", "site": line, "kind": kind, "line": line,
                      "before": "a", "after": "b"}}


@pytest.mark.req("ENV-44")
def test_survivors_caps_and_orders():
    strength = {"REQ-001": {"caught": 1, "total": 5, "faults": [
        _f("constant", 1), _f("boolop", 2), {"label": "caught", "caught": True, "fault": _f("compare", 9)["fault"]},
        _f("compare", 3), _f("not", 4)]},
        "REQ-002": {"caught": 0, "total": 2, "faults": [_f("compare", 5), _f("compare", 6)]}}
    got = survivors(strength, {"REQ-001"}, per_req=2)
    assert [s["fault"]["kind"] for s in got] == ["compare", "boolop"] and {s["rid"] for s in got} == {"REQ-001"}
    assert len(survivors(strength, {"REQ-001", "REQ-002"}, per_req=2, total=3)) == 3


@pytest.mark.req("ENV-44")
@pytest.mark.parametrize("said", ["app/x.py:12 (OP-003): a <= b → a < b", "FAULT app/x.py:12 (OP-003): a <= b → a < b",
                                  "app/x.py:12 (OP-003):  a <= b -> a < b", " app/x.py:12 (OP-003): a <= b → a < b\n"])
def test_a_fault_is_found_however_the_model_echoes_its_line(said):
    from env.testing.kill import match_label
    assert match_label(said, ["app/y.py:3 (OP-001): x → y", "app/x.py:12 (OP-003): a <= b → a < b"]) == \
        "app/x.py:12 (OP-003): a <= b → a < b"
    assert match_label("app/x.py:13 (OP-003): a <= b → a < b", ["app/x.py:12 (OP-003): a <= b → a < b"]) is None
