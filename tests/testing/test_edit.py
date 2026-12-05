"""Removing one generated test by its TestCase id (P5: a wrong test is removed with a reason, never left red)."""

import pytest

from env.testing.edit import remove_test, traced_tests

MODULE = '''"""Tests of REQ-002."""
import pytest
from app.expense_service import ExpenseService


@pytest.mark.trace("TST-023")
def test_tst023_parse_amount_happy_path():
    service = ExpenseService()
    assert service.parse_amount("12.34") == 12.34
    assert service.log is None


@pytest.mark.trace("TST-024")
def test_tst024_parse_amount_invalid():
    with pytest.raises(Exception):
        ExpenseService().parse_amount("0")
'''


@pytest.mark.req("ENV-42")
def test_remove_test_drops_only_the_traced_function_and_its_decorator():
    out = remove_test(MODULE, "TST-023")
    assert out is not None
    assert "TST-023" not in out and "test_tst023" not in out and "service.log is None" not in out
    assert traced_tests(out) == {"TST-024": "test_tst024_parse_amount_invalid"}
    compile(out, "m.py", "exec")  # still a valid module
    assert out.startswith('"""Tests of REQ-002."""\nimport pytest')


@pytest.mark.req("ENV-42")
def test_remove_test_of_an_unknown_id_or_broken_module_changes_nothing():
    assert remove_test(MODULE, "TST-999") is None
    assert remove_test("def broken(:\n", "TST-023") is None
    assert traced_tests("def broken(:\n") == {}


@pytest.mark.req("ENV-40", "ENV-42")
def test_an_assertion_that_contradicts_the_design_type_is_removed_and_the_rest_kept():
    """Live run 2026-12-03: `assert service.log is None` where the design says `log: ExpenseLog` — no code
    could pass it, so the repair loop rewrote the service again and again."""
    from env.artefacts.model import Attribute, DesignClass, ProjectModel, TypeRef
    from env.testing.edit import checks_something, drop_contradicted_asserts, never_none
    m = ProjectModel.empty("x")
    m.classes["CLS-005"] = DesignClass(id="CLS-005", name="ExpenseService", attributes=[
        Attribute(id="ATT-010", name="log", type=TypeRef(name="ExpenseLog", ref="CLS-003")),
        Attribute(id="ATT-013", name="last_error", type=TypeRef(name="str", collection="optional"))])
    names = never_none(m)
    assert names == {"log"}, "an optional attribute may well be None"
    body = ("    service = ExpenseService()\n    assert service.parse_amount('12.34') == 12.34\n"
            "    assert service.log is None\n    assert service.last_error is None\n"
            "    if True:\n        assert None == service.log\n")
    out, removed = drop_contradicted_asserts(body, names)
    assert removed == ["log is None", "log is None"]
    assert "service.log is None" not in out and "None == service.log" not in out
    assert "assert service.last_error is None" in out and "parse_amount('12.34') == 12.34" in out
    compile("def f():\n" + out, "t", "exec")  # the `if` block still has a body
    assert checks_something(out)
    only, _ = drop_contradicted_asserts("    s = ExpenseService()\n    assert s.log is None\n", names)
    assert not checks_something(only), "nothing left to check: the test is dropped"
    assert checks_something("    with pytest.raises(ValueError):\n        f()\n")


@pytest.mark.req("ENV-42")
def test_the_callers_of_an_operation_are_found_but_not_its_definition(tmp_path):
    from env.agents.failure import callers
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "service.py").write_text("class S:\n    def add_expense(self, a):\n        return a\n")
    (tmp_path / "app" / "controller.py").write_text(
        "class C:\n    def add(self, a):\n        return self.service.add_expense(a)\n")
    files = ["app/controller.py", "app/service.py"]
    assert callers(tmp_path, {"add_expense"}, files) == ["app/controller.py:3: return self.service.add_expense(a)"]
    assert callers(tmp_path, set(), files) == []


@pytest.mark.req("ENV-42")
def test_an_assertion_failure_without_a_traceback_still_shows_the_analyst_the_code_it_tests(tmp_path):
    """Live run 2026-12-03: the tests failed on assertions (no application frame), so the analyst saw "(no
    application frame)" and guessed at `load_log` for three rounds. It now gets the code of the called operations."""
    from env.agents.failure import FailureAnalyst
    from env.artefacts.model import DesignClass, Operation, ProjectModel
    from tests.fakes import scripted_llm
    app = tmp_path / "03-code" / "app"
    app.mkdir(parents=True)
    (app / "__init__.py").write_text("")
    (app / "service.py").write_text("class Service:  # trace: CLS-001\n    def load_log(self):  # trace: OP-001\n"
                                    "        self.log = []  # throws the injected log away\n        return None\n")
    m = ProjectModel.empty("x")
    m.classes["CLS-001"] = DesignClass(id="CLS-001", name="Service", operations=[Operation(id="OP-001", name="load_log")])
    llm, t = scripted_llm(tmp_path, {"failure.analyse": [{"classification": "CODE_BUG", "explanation": "e",
                                                          "file": "app/service.py", "fix": "f"}]})
    failure = ("TST-001 — keeps the injected log (failed):\n    s.load_log()\n>   assert s.log == [1]\n"
               "E   assert [] == [1]\n04-tests/test_req_001.py:9: AssertionError")
    FailureAnalyst(llm).analyse(m, tmp_path, failure, "P5")
    prompt = t.calls[0]["messages"][1]["content"]
    assert "app/service.py (whole file)" in prompt and "throws the injected log away" in prompt


@pytest.mark.req("ENV-42")
def test_one_test_body_is_replaced_and_everything_else_is_kept():
    """Live run 2026-12-04 (Jass-Tisch): four tests used seat 0, the app seats 1–4. The fix is a change in those
    tests, not a new module: the other tests, decorators and docstrings stay as they are."""
    from env.testing.edit import replace_test_body, traced_source
    src = MODULE.replace('def test_tst024_parse_amount_invalid():\n',
                         'def test_tst024_parse_amount_invalid():\n    """TST-024: rejects 0."""\n')
    out = replace_test_body(src, "TST-024", "    with pytest.raises(ValueError):\n"
                                            "        ExpenseService().parse_amount('-1')\n")
    assert out is not None
    compile(out, "m.py", "exec")
    assert traced_source(out, "TST-023") == traced_source(src, "TST-023"), "the other test is untouched"
    new = traced_source(out, "TST-024")
    assert new.startswith('@pytest.mark.trace("TST-024")\ndef test_tst024_parse_amount_invalid():\n'
                          '    """TST-024: rejects 0."""\n') and "parse_amount('-1')" in new and '"0"' not in new
    assert replace_test_body(src, "TST-999", "    pass\n") is None
    assert replace_test_body(src, "TST-024", "    if :\n") is None, "a body that does not parse is refused"


@pytest.mark.req("ENV-42")
def test_a_new_body_that_needs_a_fixture_gets_it_as_a_parameter():
    from env.testing.edit import replace_test_body, traced_source
    out = replace_test_body(MODULE, "TST-024", "    p = tmp_path / 'x.db'\n    assert p.parent.exists()\n")
    assert "def test_tst024_parse_amount_invalid(tmp_path):" in traced_source(out, "TST-024")


@pytest.mark.req("ENV-42")
def test_missing_imports_are_added_after_the_module_imports():
    from env.testing.edit import add_imports
    out = add_imports(MODULE, ["from app.expense_service import ExpenseService", "from datetime import date"])
    assert out.count("from app.expense_service import ExpenseService") == 1
    assert out.index("from datetime import date") < out.index("@pytest.mark.trace")
    compile(out, "m.py", "exec")


@pytest.mark.req("ENV-42")
def test_the_analyst_sees_every_requirement_the_failing_tests_verify_first(tmp_path):
    """Live run 2026-12-04 (Jass-Tisch): tests of REQ-008 played seat 0; "seats 1–4" is REQ-002's. The analyst saw
    neither and called it a code bug. It now sees the whole (small) code and every requirement, the tested one first."""
    from env.agents.failure import FailureAnalyst
    from env.artefacts.model import ProjectModel, Requirement, TestCase
    from tests.fakes import scripted_llm
    app = tmp_path / "03-code" / "app"
    app.mkdir(parents=True)
    (app / "__init__.py").write_text("")
    (app / "table.py").write_text("SEATS = range(1, 5)  # seats 1 to 4\n")
    m = ProjectModel.empty("x")
    m.requirements["REQ-002"] = Requirement(id="REQ-002", name="Join table", kind="functional",
                                            description="Players get seats 1 to 4 in join order.")
    m.requirements["REQ-008"] = Requirement(id="REQ-008", name="Follow suit", kind="functional",
                                            description="A player must follow the suit that was led.")
    m.tests["TST-091"] = TestCase(id="TST-091", name="follows suit", verifies=["REQ-008"])
    llm, t = scripted_llm(tmp_path, {"failure.analyse": [{"classification": "TEST_BUG", "explanation": "e",
                                                          "file": "app/table.py", "fix": "f"}]})
    FailureAnalyst(llm).analyse(m, tmp_path, "TST-091 — follows suit (failed):\nE   ValueError: Invalid seat", "P5",
                                verdicts="- earlier round 1: CODE_BUG — make seats 0-based → its change was put back")
    prompt = t.calls[0]["messages"][1]["content"]
    assert prompt.index("REQ-008 [") < prompt.index("REQ-002 [") and "seats 1 to 4 in join order" in prompt
    assert "app/table.py (whole file)" in prompt and "SEATS = range(1, 5)" in prompt
    assert "earlier round 1: CODE_BUG" in prompt
