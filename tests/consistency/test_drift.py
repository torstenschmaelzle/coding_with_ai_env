import pytest

from env.adapters.python import PythonAdapter
from env.consistency.drift import detect_drift
from tests.render.test_views import design  # noqa: F401  (fixture)


def _scaffold(model, root):
    for rel, content in PythonAdapter().scaffold(model).items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(content)
    return PythonAdapter().extract_structure(root)


@pytest.mark.req("ENV-63")
def test_names_with_spaces_and_hyphens_are_not_drift(design, tmp_path):
    """Review 2026-11-19: `Check-In Desk` / `check in` became `CheckInDesk` / `check_in` in the code, and the
    drift check reported every such element as renamed."""
    m = design.model_copy(deep=True)
    cls = next(c for c in m.classes.values() if c.operations)
    cls.name, cls.operations[0].name = "Check-In Desk", "check in"
    assert detect_drift(m, _scaffold(m, tmp_path)) == []


@pytest.mark.req("ENV-63")
def test_code_tracing_to_a_removed_design_element_is_drift(design, tmp_path):
    """Review 2026-11-19: after a class or operation was removed from the design, its code kept the
    `# trace:` comment and was silently skipped — the drift report stayed empty."""
    code = _scaffold(design, tmp_path)
    m = design.model_copy(deep=True)
    cls = next(c for c in m.classes.values() if c.operations)
    op = cls.operations.pop(0)
    found = {(f.kind, f.design_id) for f in detect_drift(m, code)}
    assert ("stale_trace", op.id) in found
    del m.classes[cls.id]
    stale = {f.design_id for f in detect_drift(m, code) if f.kind == "stale_trace"}
    assert stale >= {cls.id, op.id, *(a.id for a in cls.attributes)}
