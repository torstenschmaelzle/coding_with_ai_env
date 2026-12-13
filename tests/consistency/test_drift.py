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


WRAPPED = '''class GameService:  # trace: CLS-003
    """Owns the game rules."""

    def __init__(self, repository=None, game_repository=None) -> None:
        self.repository = (
            repository
            if repository is not None
            else (game_repository if game_repository is not None else object())
        )  # trace: ATT-007
        self.label = (  # trace: ATT-008
            "game"
        )
        self.helper = None
'''


@pytest.mark.req("ENV-63")
def test_an_attribute_written_over_several_lines_is_found_by_its_trace(tmp_path):
    """Tic-tac-toe live run 2026-12-11: the CodeAgent wrapped `self.repository = (...)  # trace: ATT-007` over five
    lines, the comment on the closing line. The adapter read only the first line, so P4 reported the attribute as
    "in the design but not in the code" — valid code that no repair could change into anything the check saw."""
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "game_service.py").write_text(WRAPPED)
    attrs = {s.qualname: s.trace_id for s in PythonAdapter().extract_structure(tmp_path).symbols
             if s.kind == "attribute"}
    assert attrs == {"GameService.repository": "ATT-007", "GameService.label": "ATT-008"}, \
        "an untraced assignment (self.helper) is still not an attribute"
