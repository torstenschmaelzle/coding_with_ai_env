import pytest

from env.testing.runner import run_tests


@pytest.mark.req("ENV-41")
def test_one_module_that_does_not_import_does_not_stop_the_others(tmp_path):
    """Live run 2026-12-02: `from app import app` in test_req_009.py stopped pytest from collecting the other
    126 tests; P5 saw 0 passed, 0 failed, 2 errors and every requirement untested."""
    (tmp_path / "03-code" / "app").mkdir(parents=True)
    (tmp_path / "03-code" / "app" / "__init__.py").write_text("")
    (tmp_path / "03-code" / "app" / "calc.py").write_text("def add(a, b):\n    return a + b\n")
    tests = tmp_path / "04-tests"
    tests.mkdir()
    (tests / "test_req_001.py").write_text("from app.calc import add\n\n\ndef test_tst001_adds():\n    assert add(1, 2) == 3\n")
    (tests / "test_req_009.py").write_text("from app import app\n\n\ndef test_tst009_never():\n    assert app\n")
    run = run_tests(tmp_path)
    by = {c.tst: c.outcome for c in run.cases if c.tst}
    assert by == {"TST-001": "passed"}, "the module that imports still runs"
    broken = [c for c in run.cases if c.outcome == "error"]
    assert broken and any("test_req_009.py" in c.message for c in broken), "the broken module is named"


@pytest.mark.req("ENV-42")
def test_a_test_module_that_does_not_import_is_a_test_bug_without_asking_the_analyst(tmp_path):
    """Same run: the FailureAnalyst called the ImportError a glue bug and tried to write app/__init__.py (refused);
    the repair stopped with "no progress". A module that does not import is a test bug by definition."""
    from env.orchestrator.graph import collection_error
    (tmp_path / "03-code" / "app").mkdir(parents=True)
    (tmp_path / "03-code" / "app" / "__init__.py").write_text("")
    (tmp_path / "04-tests").mkdir()
    (tmp_path / "04-tests" / "test_req_009.py").write_text("from app import app\n\n\ndef test_tst009_x():\n    assert app\n")
    run = run_tests(tmp_path)
    failure = "\n".join(c.message for c in run.cases if c.outcome == "error")
    assert collection_error({"failure": failure}).startswith("ImportError while importing test module")
    assert collection_error({"failure": "AssertionError: assert 2 == 3"}) is None


@pytest.mark.req("ENV-41")
def test_a_data_file_the_app_writes_into_its_package_is_restored_after_each_test(tmp_path):
    """Live run 2026-12-02: the app kept its tasks in app/data/tasks.json (next to the module, as the platform says);
    every test that added a task left it there, later tests saw 15 tasks instead of 1 and the deployed app shipped
    with them. The generated conftest puts every file under 03-code back as it was after each test."""
    from env.agents.test import CONFTEST
    app = tmp_path / "03-code" / "app"
    (app / "data").mkdir(parents=True)
    (app / "__init__.py").write_text("")
    (app / "data" / "tasks.json").write_text("[]")
    (app / "store.py").write_text(
        "import json\nfrom pathlib import Path\nFILE = Path(__file__).parent / 'data' / 'tasks.json'\n"
        "def add(t):\n    FILE.write_text(json.dumps(json.loads(FILE.read_text()) + [t]))\n"
        "    (FILE.parent / 'new.log').write_text('x')\n"
        "def count():\n    return len(json.loads(FILE.read_text()))\n")
    tests = tmp_path / "04-tests"
    tests.mkdir()
    (tests / "conftest.py").write_text(CONFTEST)
    (tests / "test_req_001.py").write_text(
        "from app.store import add, count\n\n\n"
        "def test_tst001_first():\n    add('a')\n    assert count() == 1\n\n\n"
        "def test_tst002_second():\n    add('b')\n    assert count() == 1\n")
    run = run_tests(tmp_path)
    assert {c.tst: c.outcome for c in run.cases if c.tst} == {"TST-001": "passed", "TST-002": "passed"}, run.output
    assert (app / "data" / "tasks.json").read_text() == "[]", "the shipped data file is as it was"
    assert not (app / "data" / "new.log").exists(), "a file a test made is removed again"
