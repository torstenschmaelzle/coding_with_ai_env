"""One call each (ADR 0035): the app, its tests and each repair are ONE call that sees everything.

Room booking 2026-12-06: one call per class, ~40 parallel test calls (137 tests) and a repair tool loop that read
files one by one; the parts did not fit together and the repair rounds ended at their cap with nothing fixed."""
import json

import pytest

from env.agents.code import CodeAgent
from env.agents.repair import RepairAgent
from env.agents.test import TestAgent as Agent  # not collected by pytest
from env.llm.transport import Completion
from env.testing.derive import PlannedCase, TestPlan, capped
from env.tools import ToolContext
from tests.agents.test_code_whole_file import BOOKING_FILE, SERVICE_BAD, SERVICE_FILE, check
from tests.fakes import scripted_llm
from tests.render.test_views import design  # noqa: F401  (fixture)
from tests.testing.test_derive import _model

MAIN = ("# trace: CMP-001\nimport argparse\n\n\ndef main():\n    argparse.ArgumentParser(prog='rooms').parse_args()\n"
        "\n\nif __name__ == '__main__':\n    main()\n")


def _app(service: str, extra: list | None = None) -> dict:
    return {"kind": "cli", "run": "python -m app.main", "port": None, "health": None, "dependencies": [],
            "files": [{"path": "app/booking.py", "content": BOOKING_FILE},
                      {"path": "app/booking_service.py", "content": service},
                      {"path": "app/main.py", "content": MAIN}, *(extra or [])]}


class WholeApp:
    """Answers the whole-app prompt with the given answers in turn."""

    def __init__(self, *answers):
        self.answers, self.calls = list(answers), []

    def complete(self, model, messages, temperature, json_mode, reasoning=None):
        assert "[prompt:code.all]" in messages[0]["content"], "lean mode writes the app in one prompt"
        self.calls.append(messages[1]["content"])
        return Completion(json.dumps(self.answers.pop(0)), 10, 10)


def _agent(tmp_path, transport) -> CodeAgent:
    llm, _ = scripted_llm(tmp_path, {})
    llm._transport = transport
    return CodeAgent(llm)


@pytest.mark.req("ENV-30", "ENV-31")
def test_the_whole_app_is_one_call_that_sees_every_skeleton_and_requirement(design, tmp_path):
    t = WholeApp(_app(SERVICE_FILE))
    out = _agent(tmp_path, t).generate(design)
    assert len(t.calls) == 1, "no call per class, no separate entry point call"
    prompt = t.calls[0]
    assert "--- app/booking.py ---" in prompt and "--- app/booking_service.py ---" in prompt, "every skeleton"
    assert "AC-" in prompt and "given" in prompt, "the acceptance criteria are the behaviour"
    check(design, out.files, tmp_path / "code")  # names, signatures and traces of the design stay
    assert "def _check_length(self, start, end)" in out.files["app/booking_service.py"]
    assert out.files["app/main.py"] == MAIN and out.entry.run == "python -m app.main"
    assert not out.warnings, out.warnings


@pytest.mark.req("ENV-30", "ENV-31", "ENV-05")
def test_problems_go_back_once_with_the_current_files_and_only_changed_files_return(design, tmp_path):
    fix = {"kind": "cli", "run": "python -m app.main", "files": [
        {"path": "app/booking_service.py", "content": SERVICE_FILE}]}
    t = WholeApp(_app(SERVICE_BAD, [{"path": "../../etc/passwd", "content": "x"}]), fix)
    out = _agent(tmp_path, t).generate(design)
    assert len(t.calls) == 2, "one more call, only because the checks found something"
    for problem in ("fly_to_moon", "helper", "requests", "list_bookings", "CHANGE", "--- app/main.py ---"):
        assert problem in t.calls[1], problem
    check(design, out.files, tmp_path / "code")
    assert "raise ValueError" in out.files["app/booking_service.py"]
    assert out.files["app/main.py"] == MAIN, "a file the fix did not return stays"
    assert any("passwd" in w for w in out.warnings), "a path outside the app is dropped"
    assert not [w for w in out.warnings if "still open" in w], out.warnings


@pytest.mark.req("ENV-30", "ENV-31", "NFR-06")
def test_problems_still_open_go_back_again_up_to_three_fix_calls(design, tmp_path):
    """2026-12-11, one rule for every loop: a fix call that leaves a problem is followed by another, told what is
    still open with the files as they are now; after three the rest is a warning for the gate."""
    bad = {"kind": "cli", "run": "python -m app.main", "files": [
        {"path": "app/booking_service.py", "content": SERVICE_BAD}]}
    good = {"kind": "cli", "run": "python -m app.main", "files": [
        {"path": "app/booking_service.py", "content": SERVICE_FILE}]}
    t = WholeApp(_app(SERVICE_BAD), bad, good)
    out = _agent(tmp_path, t).generate(design)
    assert len(t.calls) == 3, "the second fix comes because the first left problems"
    assert "STILL there" in t.calls[2] and "Attempt 2 of 3" in t.calls[2]
    assert "STILL there" not in t.calls[1], "the first fix is not told about earlier ones"
    assert not [w for w in out.warnings if "still open" in w], out.warnings
    t = WholeApp(_app(SERVICE_BAD), bad, bad, bad)
    out = _agent(tmp_path, t).generate(design)
    assert len(t.calls) == 4, "three fix calls, then it stops"
    assert [w for w in out.warnings if "still open" in w], "what is left goes to the gate"


def _cases_of(messages) -> list[tuple[str, int]]:
    import re
    out, rid = [], None
    for line in messages[1]["content"].splitlines():
        if m := re.match(r"^(REQ-\d+) ", line):
            rid = m.group(1)
        elif m := re.match(r"^  (\d+): \(", line):
            out.append((rid, int(m.group(1))))
    return out


@pytest.mark.req("ENV-40")
def test_all_tests_are_one_call_and_land_in_their_requirement_modules(tmp_path):
    m = _model()
    plan = TestPlan({"REQ-001": [PlannedCase("REQ-001", "AC-001", "Given …"),
                                 PlannedCase("REQ-001", "OP-001", "Unit", "happy path", "unit")],
                     "REQ-002": [PlannedCase("REQ-002", "AC-001", "Given …", "boundary")]})

    def answer(messages):
        return {"imports": [], "tests": [{"requirement": rid, "case": i, "name": f"{rid} {i}", "body": "assert True"}
                                         for rid, i in _cases_of(messages)]
                + [{"requirement": "REQ-777", "case": 0, "name": "stray", "body": "assert True"}]}
    llm, t = scripted_llm(tmp_path, {"test.all": [answer]})
    b = Agent(llm).generate(m, plan)
    assert [c["prompt"] for c in t.calls] == ["test.all"], "one call for every requirement and kind"
    assert len(b.functions) == 3 and sorted(b.module_of.values()) == ["REQ-001", "REQ-001", "REQ-002"]
    assert b.tokens == 60, "the one call is counted once"
    assert not [w for w in b.warnings if "without a test" in w], b.warnings



@pytest.mark.req("ENV-40")
def test_an_answer_without_any_test_is_written_again_in_two_halves(tmp_path):
    """Tic-tac-toe rerun 2026-12-12: the one call reasoned through its whole output cap and gave no text; the JSON
    repair made '{"tests": []}' of it, 0 tests were kept, and three repair rounds could not write a test suite."""
    m = _model()
    plan = TestPlan({"REQ-001": [PlannedCase("REQ-001", "AC-001", "Given …")],
                     "REQ-002": [PlannedCase("REQ-002", "AC-001", "Given …")],
                     "REQ-003": [PlannedCase("REQ-003", "AC-001", "Given …")]})

    def answer(messages):
        return {"imports": [], "tests": [{"requirement": rid, "case": i, "name": f"{rid} {i}", "body": "assert True"}
                                         for rid, i in _cases_of(messages)]}
    llm, t = scripted_llm(tmp_path, {"test.all": [{"imports": [], "tests": []}, answer, answer]})
    notes = []
    b = Agent(llm).generate(m, plan, progress=lambda msg, res=None: notes.append(msg))
    assert [c["prompt"] for c in t.calls] == ["test.all"] * 3, "the empty answer, then one call per half"
    asked = [sorted({rid for rid, _ in _cases_of(c["messages"])}) for c in t.calls[1:]]
    assert asked == [["REQ-001"], ["REQ-002", "REQ-003"]] or asked == [["REQ-001", "REQ-002"], ["REQ-003"]], asked
    assert sorted(b.module_of.values()) == ["REQ-001", "REQ-002", "REQ-003"]
    assert any("no test" in n and "halves" in n for n in notes), notes


@pytest.mark.req("ENV-40")
def test_one_requirement_without_a_test_is_not_split_further(tmp_path):
    m = _model()
    plan = TestPlan({"REQ-001": [PlannedCase("REQ-001", "AC-001", "Given …")]})
    llm, t = scripted_llm(tmp_path, {"test.all": [{"imports": [], "tests": []}]})
    b = Agent(llm).generate(m, plan)
    assert [c["prompt"] for c in t.calls] == ["test.all"] and not b.functions

@pytest.mark.req("ENV-40")
def test_one_case_per_acceptance_criterion_and_one_through_the_web_app():
    """2026-12-11: the cap of three left 9 of 35 tic-tac-toe criteria untested; every planned case (192) left 11 %
    wrong tests. Now every acceptance criterion gets its test, plus one end-to-end case; the other techniques only
    for a requirement without criteria, up to the cap."""
    ac = [PlannedCase("REQ-1", f"AC-{i}", "Given …") for i in range(5)]
    extra = [PlannedCase("REQ-1", "BR-1", "rule", "boundary"), PlannedCase("REQ-1", "OP-1", "op", "happy path", "unit")]
    system = PlannedCase("REQ-1", "UC-1", "flow", "system", "system", "integration")
    assert capped([*ac, *extra, system], 3) == [*ac, system], "every criterion, more than the cap"
    assert capped([ac[0], *extra], 3) == [ac[0]], "no boundary or negative case beside a criterion"
    assert capped([*extra, system], 2) == [extra[0], system], "no criterion: up to the cap, the web app kept"
    assert capped([system, extra[0]], 1) == [system]


def _project(tmp_path):
    root = tmp_path / "p"
    (root / "03-code" / "app").mkdir(parents=True)
    (root / "04-tests").mkdir()
    (root / "03-code" / "app" / "booking_service.py").write_text(SERVICE_BAD)
    (root / "04-tests" / "conftest.py").write_text("# environment setup\n")
    (root / "04-tests" / "test_req_001.py").write_text("def test_tst001_book():\n    assert False\n")
    return root


@pytest.mark.req("ENV-41", "ENV-42", "NFR-02")
def test_a_repair_is_one_call_with_every_file_in_view_and_writes_only_what_is_allowed(design, tmp_path):
    root = _project(tmp_path)
    answer = {"summary": "the service lacked the length rule", "files": [
        {"path": "03-code/app/booking_service.py", "content": SERVICE_FILE, "why": "rule"},
        {"path": "04-tests/conftest.py", "content": "boom\n"},
        {"path": "04-tests/test_req_001.py", "content": "def broken(:\n"},
        {"path": "05-deploy/Dockerfile", "content": "FROM x\n"}], "set_aside": [], "remaining": []}
    llm, t = scripted_llm(tmp_path, {"repair.oneshot": [answer]})
    res = RepairAgent(llm).repair(
        design, root, [{"key": "g1", "tests": ["TST-001"], "failure": "AssertionError"}], "P5", ToolContext(root))
    assert len(t.calls) == 1
    prompt = t.calls[0]["messages"][1]["content"]
    assert "--- 03-code/app/booking_service.py ---" in prompt and "def fly_to_moon" in prompt, "the code, whole"
    assert "--- 04-tests/test_req_001.py ---" in prompt and "assert False" in prompt, "the tests, whole"
    fixed = (root / "03-code/app/booking_service.py").read_text()
    assert "def _check_length(self, start, end)" in fixed and "raise ValueError" in fixed, "the fix is written"
    assert (root / "04-tests/conftest.py").read_text() == "# environment setup\n", "the test setup is not the agent's"
    assert "assert False" in (root / "04-tests/test_req_001.py").read_text(), "a file that does not parse is refused"
    assert not (root / "05-deploy").exists()
    assert [c.file for c in res.value.changed] == ["03-code/app/booking_service.py"]
    assert "not applied" in res.value.summary and "does not parse" in res.value.summary


@pytest.mark.req("ENV-41", "NFR-02")
def test_a_cut_off_repair_that_drops_designed_code_is_refused(design, tmp_path):
    """Room booking 2026-12-06: a repair answer cut off at the output cap left app_repository.py a bare docstring;
    every test module failed to import AppRepository."""
    root = _project(tmp_path)
    keep = "class Repo:  # trace: CLS-009\n    def save(self):  # trace: OP-001\n        pass\n"
    (root / "03-code/app/repo.py").write_text(keep)
    answer = {"summary": "s", "files": [{"path": "03-code/app/repo.py", "content": '"""Repo."""\n'}]}
    llm, _ = scripted_llm(tmp_path, {"repair.oneshot": [answer]})
    res = RepairAgent(llm).repair(design, root, [{"key": "g", "failure": "x"}], "P5", ToolContext(root))
    assert (root / "03-code/app/repo.py").read_text() == keep
    assert "CLS-009" in res.value.summary and "OP-001" in res.value.summary and not res.value.changed




@pytest.mark.req("ENV-42", "NFR-06")
def test_the_repair_call_shows_the_failing_test_files_and_names_the_passing_ones(tmp_path):
    """Test-volume experiment 2026-12-11: 173 passing tests were 80 % of the repair call. Only the files with a
    failing test are shown whole (the code always); the others are named, so the agent knows they must keep passing.
    A failure without tests (the app does not start) still shows every test file."""
    from env.agents.repair import RepairAgent, failing_test_files
    (tmp_path / "03-code/app").mkdir(parents=True)
    (tmp_path / "03-code/app/game.py").write_text("X = 1\n")
    (tmp_path / "04-tests").mkdir()
    (tmp_path / "04-tests/conftest.py").write_text("# fixtures\n")
    (tmp_path / "04-tests/test_req_001.py").write_text("def test_tst0001_a():\n    assert True\n")
    (tmp_path / "04-tests/test_req_002.py").write_text("def test_tst0002_b():\n    assert False\n")
    shown = failing_test_files(tmp_path, [{"key": "04-tests/test_req_002.py", "tests": ["TST-0002"]}])
    assert shown == {"04-tests/test_req_002.py"}
    view = RepairAgent._files(tmp_path, shown)
    assert "assert False" in view and "X = 1" in view and "# fixtures" in view
    assert "assert True" not in view and "04-tests/test_req_001.py" in view, "a passing file is named, not shown"
    assert failing_test_files(tmp_path, [{"key": "deployment", "tests": []}]) is None
    assert "assert True" in RepairAgent._files(tmp_path, None)


@pytest.mark.req("ENV-41")
def test_tests_may_import_the_whole_standard_library():
    """Departure board 2026-12-12: `import threading` was dropped 20 times by a hand-made list of modules."""
    from env.agents.test import ALLOWED_IMPORT
    for ok in ("import threading", "from concurrent.futures import ThreadPoolExecutor", "import urllib.parse",
               "from unittest.mock import patch", "from app.board import Board", "import pytest",
               "from http.server import HTTPServer, BaseHTTPRequestHandler", "import socketserver"):
        assert ALLOWED_IMPORT.match(ok), ok
    for bad in ("import requests", "import numpy", "from httpx import get", "import socket", "from http import client",
                "import http.client", "from http.client import HTTPConnection"):
        assert not ALLOWED_IMPORT.match(bad), bad


@pytest.mark.req("ENV-30")
def test_a_critic_finding_about_what_the_code_is_built_from_always_counts():
    """Departure board 2026-12-11: a broken signature was marked "diagram only" and never applied."""
    from env.agents.critic import CritiqueFinding
    sig = CritiqueFinding(kind="inconsistency", elements=["CLS-001"], why="the signature of find() has no stop id",
                          affects_app=False)
    op = CritiqueFinding(kind="naming", elements=["OP-004"], why="unclear name", affects_app=False)
    layout = CritiqueFinding(kind="naming", elements=["CLS-002"], why="the box label is long", affects_app=False)
    assert sig.affects_app and op.affects_app and not layout.affects_app
