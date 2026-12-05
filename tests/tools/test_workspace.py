"""The RepairAgent's workspace tools (ADR 0028): read and write inside 03-code/04-tests only, run the tests, and set a
wrong test aside as a proposal — never more than a share of the tests, never the last test of a criterion."""

import shutil
from pathlib import Path

import pytest

from env.artefacts.model import TestCase as Case
from env.testing.runner import run_tests, set_aside
from env.tools import TOOLS, ToolContext, Toolbox


@pytest.fixture(scope="module")
def deployed_root(tmp_path_factory):
    from tests.orchestrator.test_tickets import deployed
    tmp = tmp_path_factory.mktemp("ws")
    _, _, view, _ = deployed(tmp)
    return Path(view.values["project_root"])


@pytest.fixture
def ctx(deployed_root, tmp_path):
    root = tmp_path / "p"
    shutil.copytree(deployed_root, root, ignore=shutil.ignore_patterns(".git"))
    return ToolContext(root)


def call(ctx, name, **args):
    return TOOLS[name].run(ctx, args)


@pytest.mark.req("NFR-02")
def test_files_are_read_and_written_only_inside_code_and_tests(ctx):
    assert "app/" in call(ctx, "list_files", folder="03-code")
    assert "   1 " in call(ctx, "read_file", path="04-tests/test_req_001.py"), "with line numbers"
    for bad in ("model/model.json", "../outside.py", "03-code/../../x.py"):
        assert "outside" in call(ctx, "write_file", path=bad, content="x = 1\n")
    assert "outside" in call(ctx, "read_file", path="model/model.json")
    assert "does not parse" in call(ctx, "write_file", path="03-code/app/x.py", content="def (:\n")
    assert not (ctx.project_root / "03-code/app/x.py").exists()
    assert "created" in call(ctx, "write_file", path="03-code/app/x.py", content="X = 1\n")


@pytest.mark.req("ENV-41", "ENV-42")
def test_run_tests_shows_what_fails_with_its_assertion(ctx):
    assert "2 passed" in call(ctx, "run_tests")
    f = ctx.project_root / "04-tests/test_req_001.py"
    f.write_text(f.read_text() + "\n\ndef test_tst901_broken():\n    assert 1 == 2\n")
    out = call(ctx, "run_tests", paths=["04-tests/test_req_001.py"])
    assert "1 failed" in out and "TST-901" in out and "assert 1 == 2" in out


@pytest.mark.req("NFR-06")
def test_a_write_makes_the_same_call_fresh_again(ctx):
    box = Toolbox(ctx, ("run_tests", "write_file"))
    box.run("run_tests", "{}")
    assert box.run("run_tests", "{}").startswith("You already called"), "nothing changed in between"
    box.run("write_file", '{"path": "03-code/app/y.py", "content": "Y = 2\\n"}')
    assert not box.run("run_tests", "{}").startswith("You already called"), "the project changed"
    assert not box.stuck


def _sibling(ctx, failing=True):
    """A second test of AC-001 (TST-900), failing unless `failing` is False; the model learns it in memory."""
    model = ctx.model
    model.tests["TST-900"] = Case(id="TST-900", name="extra", verifies=["REQ-001", "AC-001"], oracle_ref="AC-001")
    f = ctx.project_root / "04-tests/test_req_001.py"
    f.write_text(f.read_text() + f"\n\ndef test_tst900_extra():\n    assert {'1 == 2' if failing else 'True'}\n")
    return model


@pytest.mark.req("ENV-42", "NFR-06")
def test_a_wrong_failing_test_is_set_aside_and_stops_running(ctx):
    _sibling(ctx)
    out = call(ctx, "set_aside_test", test="TST-900", criterion="AC-001", reason="asserts 1 == 2, nobody asked")
    assert "set aside" in out
    assert set_aside(ctx.project_root)["TST-900"]["criterion"] == "AC-001"
    run = run_tests(ctx.project_root)
    assert "TST-900" not in {c.tst for c in run.cases} and run.set_aside == ["TST-900"]
    from env.testing.runner import req_status
    assert req_status(ctx.model, run)["REQ-001"] == "partial", "never green while a test waits for a decision"


@pytest.mark.req("ENV-42", "NFR-06")
@pytest.mark.parametrize("args, why", [
    ({"test": "TST-999", "criterion": "AC-001", "reason": "x"}, "no test"),
    ({"test": "TST-900", "criterion": "AC-777", "reason": "x"}, "not a criterion"),
    ({"test": "TST-900", "criterion": "AC-001", "reason": " "}, "say why"),
    ({"test": "TST-002", "criterion": "AC-002", "reason": "x"}, "last test"),
])
def test_setting_aside_is_refused_without_a_basis(ctx, args, why):
    _sibling(ctx)
    assert why in call(ctx, "set_aside_test", **args) and not set_aside(ctx.project_root)


@pytest.mark.req("ENV-42")
def test_a_passing_test_is_never_set_aside(ctx):
    _sibling(ctx, failing=False)
    assert "passes" in call(ctx, "set_aside_test", test="TST-900", criterion="AC-001", reason="x")


@pytest.mark.req("NFR-06")
def test_only_a_share_of_the_tests_may_wait_at_once(ctx, monkeypatch):
    import env.tools.workspace as ws
    _sibling(ctx)
    monkeypatch.setattr(ws, "SET_ASIDE_SHARE", 0.0)  # a share of 0 still allows one
    assert "set aside" in call(ctx, "set_aside_test", test="TST-900", criterion="AC-001", reason="x")
    ctx.model.tests["TST-902"] = Case(id="TST-902", name="x", verifies=["REQ-002", "AC-002"], oracle_ref="AC-002")
    assert "already wait" in call(ctx, "set_aside_test", test="TST-902", criterion="AC-002", reason="x")
