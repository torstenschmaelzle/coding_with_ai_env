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


