"""LLM bodies whose first line is flush and whose other lines keep the indentation of the def they were cut from.

Room booking run 2026-12-05 (DeepSeek): every such test was dropped ("unexpected indent, line 3") and
`Equipment.is_valid` stayed a stub ("body not usable (IndentationError …)")."""
import ast
import textwrap

import pytest

from env.adapters.python import PythonAdapter, dedent_body

FLUSH_FIRST = 'name = self.name or ""\n        if len(name) > 200:\n            return False\n        return True\n'
SOURCE = 'class Equipment:\n    name: str = ""\n\n    def is_valid(self) -> bool:\n        raise NotImplementedError\n'


@pytest.mark.req("ENV-40")
def test_a_flush_first_line_with_an_indented_rest_is_put_on_one_level():
    assert dedent_body(FLUSH_FIRST) == 'name = self.name or ""\nif len(name) > 200:\n    return False\nreturn True'


@pytest.mark.req("ENV-40")
@pytest.mark.parametrize("body", ["if x:\n    y = 1\nz = 2", "    a = 1\n    b = 2", "a = 1\nb = 2"])
def test_a_body_that_is_already_valid_keeps_its_shape(body):
    assert dedent_body(body) == textwrap.dedent(body).strip("\n")


@pytest.mark.req("ENV-40")
def test_the_code_adapter_accepts_such_a_body():
    out = PythonAdapter().replace_body(SOURCE, "Equipment.is_valid", FLUSH_FIRST)
    ns: dict = {}
    exec(out, ns)
    assert ns["Equipment"]().is_valid() is True


@pytest.mark.req("ENV-40")
def test_a_generated_test_with_such_a_body_is_kept():
    from env.agents.test import _indent
    ast.parse("def f():\n" + _indent('svc = make()\n    assert svc.ok\n    assert svc.n == 1'))
