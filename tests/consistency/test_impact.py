"""ADR 0014: one step downstream from a change, with the reason."""

import pytest

from env.adapters.python import PythonAdapter
from env.consistency.impact import compute_impact, dependents
from tests.render.test_views import design  # noqa: F401  (fixture)


def _code(model, root):
    for rel, content in PythonAdapter().scaffold(model).items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(content)
    return PythonAdapter().extract_structure(root)


@pytest.mark.req("ENV-61", "ENV-62")
def test_a_changed_requirement_reaches_its_use_cases_classes_and_tests(design):
    uc = next(u for u, x in design.use_cases.items() if x.name == "Book room")
    imp = compute_impact(design, {"REQ-001"})
    assert uc in imp.elements and imp.elements[uc] == "REQ-001 changed"
    assert "CLS-003" in imp.elements, "BookingService refines REQ-001"
    assert "REQ-002" not in imp.elements, "siblings are not dependents (conflicts are checked separately)"
    assert imp.untouched > 0 and "unchanged" in imp.summary()


@pytest.mark.req("ENV-61", "ENV-62")
def test_a_changed_operation_reaches_the_sequences_that_call_it_and_its_code(design, tmp_path):
    code = _code(design, tmp_path)
    book = next(o.id for o in design.classes["CLS-003"].operations if o.name == "book")
    imp = compute_impact(design, {book}, code)
    assert "SEQ-001" in imp.elements, "the sequence message calls BookingService.book"
    assert imp.code_files == {"app/booking_service.py": f"{book} changed"}
    assert "CLS-003" not in imp.elements, "the owner itself is what changed, not a dependent"


@pytest.mark.req("ENV-61")
def test_one_step_only(design):
    deps = dependents(design)
    assert all(isinstance(v, set) for v in deps.values())
    imp = compute_impact(design, {"ENM-001"})
    assert "SM-001" in imp.elements, "the state machine's status enum changed"
    assert not {"SEQ-001"} & set(imp.elements), "nothing two steps away"


@pytest.mark.req("ENV-61", "ENV-62")
def test_the_closure_reaches_everything_downstream_with_the_chain_as_reason(design, tmp_path):
    """ADR 0016: a requirement change shows its FULL impact, not only the first step."""
    from env.consistency.impact import impact_closure, owners
    code = _code(design, tmp_path)
    one, full = compute_impact(design, {"REQ-002"}, code), impact_closure(design, {"REQ-002"}, code)
    assert set(one.elements) < set(full.elements), "more than one step"
    assert full.code_files, "down to the code"
    assert full.untouched == len(set(owners(design).values())) - 1 - len(full.elements)
