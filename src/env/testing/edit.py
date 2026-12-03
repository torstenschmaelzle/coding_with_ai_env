"""Deterministic edits of a generated test module (no LLM): remove one test by its TestCase id.

A failing test is never left failing (P5): the code is fixed, the test is fixed, or the test is removed with a
recorded reason — e.g. it asserts something no requirement or design element says (live run 2026-12-03:
`assert service.log is None` on a private attribute the design types as ExpenseLog).
"""

# implements: ENV-41, ENV-42

import ast
import re


def _trace_ids(fn: ast.FunctionDef) -> set[str]:
    """The TST ids in a function's `@pytest.mark.trace("TST-…")` decorators."""
    ids = set()
    for d in fn.decorator_list:
        if isinstance(d, ast.Call) and getattr(d.func, "attr", None) == "trace":
            ids |= {a.value for a in d.args if isinstance(a, ast.Constant) and isinstance(a.value, str)}
    return ids


def traced_tests(source: str) -> dict[str, str]:
    """TST id → test function name for every traced test in a module ({} if it does not parse)."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return {}
    return {tid: fn.name for fn in tree.body if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef))
            for tid in _trace_ids(fn)}


def remove_test(source: str, tid: str) -> str | None:
    """`source` without the test function traced to `tid` (decorators and body), or None if there is none."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return None
    fn = next((f for f in tree.body if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))
               and tid in _trace_ids(f)), None)
    if fn is None:
        return None
    lines = source.splitlines(keepends=True)
    first = min([fn.lineno, *(d.lineno for d in fn.decorator_list)]) - 1
    out = "".join(lines[:first]) + "".join(lines[fn.end_lineno:])
    return re.sub(r"\n{4,}", "\n\n\n", out)


def never_none(model) -> set[str]:
    """Attribute names the design types as a value that is never None, in every class that has them."""
    typed: dict[str, set[bool]] = {}
    for c in model.classes.values():
        for a in c.attributes:
            typed.setdefault(a.name, set()).add(a.type.collection != "optional" and a.type.name not in ("None", ""))
    return {name for name, kinds in typed.items() if kinds == {True}}


def _none_check(node: ast.AST, names: set[str]) -> str | None:
    """`x.attr is None` / `x.attr == None` on a never-None attribute: the attribute's name, else None."""
    if not (isinstance(node, ast.Compare) and len(node.ops) == 1 and isinstance(node.ops[0], (ast.Is, ast.Eq))):
        return None
    left, right = node.left, node.comparators[0]
    for a, b in ((left, right), (right, left)):
        if isinstance(a, ast.Attribute) and a.attr in names and isinstance(b, ast.Constant) and b.value is None:
            return a.attr
    return None


def drop_contradicted_asserts(body: str, names: set[str]) -> tuple[str, list[str]]:
    """A test body without the assertions that contradict the design: `assert service.log is None` where the
    design types `log` as ExpenseLog (live run 2026-12-03: TST-023/024/127 could never pass, whatever the code).
    Each such `assert` becomes `pass` (a block never ends up empty). Returns the body and what was removed."""
    try:
        tree = ast.parse("def f():\n" + body)
    except SyntaxError:
        return body, []
    hits = [(n, attr) for n in ast.walk(tree) if isinstance(n, ast.Assert)
            for attr in [_none_check(n.test, names)] if attr]
    if not hits:
        return body, []
    lines = ("def f():\n" + body).splitlines()
    for n, _ in sorted(hits, key=lambda h: -h[0].lineno):
        indent = lines[n.lineno - 1][:len(lines[n.lineno - 1]) - len(lines[n.lineno - 1].lstrip())]
        lines[n.lineno - 1:n.end_lineno] = [indent + "pass"]
    return "\n".join(lines[1:]), [f"{attr} is None" for _, attr in hits]


def checks_something(body: str) -> bool:
    """Whether a test body still checks anything: an assert, or a `pytest.raises` block."""
    try:
        tree = ast.parse("def f():\n" + body)
    except SyntaxError:
        return True
    return any(isinstance(n, ast.Assert) or isinstance(n, ast.Attribute) and n.attr == "raises" for n in ast.walk(tree))
