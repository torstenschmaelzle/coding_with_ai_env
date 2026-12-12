"""After a changed design is brought into the code, the tests of unchanged requirements must still pass (ADR 0014)."""
import pytest

from env.orchestrator.graph import broken_tests_text, kept_test_paths
from env.testing.runner import CaseResult, TestRun


@pytest.mark.req("ENV-31", "ENV-62")
def test_the_kept_tests_are_those_whose_requirement_did_not_change(tmp_path):
    """Departure board rerun 2026-12-12 (CR-005): the update rewrote main.py's route wiring that 14 tests of
    unchanged requirements relied on; nothing in P4 noticed."""
    tests = tmp_path / "04-tests"
    (tests / "regression").mkdir(parents=True)
    for name in ("test_req_001.py", "test_req_002.py", "test_req_003.py", "conftest.py", "regression/test_cr_004.py"):
        (tests / name).write_text("")
    suspect = {"test_req_001.py": "suspect: REQ-001 changed",
               "test_req_002.py": "suspect: through UC-001, which changed",
               "test_req_003.py": "suspect: uses BoardService, which changed"}
    assert kept_test_paths(tmp_path, suspect) == ["04-tests/regression/test_cr_004.py", "04-tests/test_req_002.py"]


@pytest.mark.req("ENV-31")
def test_no_tests_yet_means_nothing_to_keep(tmp_path):
    assert kept_test_paths(tmp_path, {}) == []


@pytest.mark.req("ENV-31")
def test_the_follow_up_names_each_failing_test_with_the_end_of_its_message():
    run = TestRun(cases=[CaseResult("test_tst001_board", "TST-001", "failed", "x" * 900 + "AttributeError: __self__"),
                         CaseResult("test_tst002_ok", "TST-002", "passed"),
                         CaseResult("test_tst003_cut", "TST-003", "error", "ImportError: fake_client")])
    text = broken_tests_text(run)
    assert "test_tst001_board" in text and text.count("x") <= 400 and "AttributeError: __self__" in text
    assert "test_tst002_ok" not in text and "ImportError: fake_client" in text
