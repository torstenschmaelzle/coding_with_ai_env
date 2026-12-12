"""A module whose design element is gone is removed in a change, wherever in the file its class line is."""
import pytest

from env.orchestrator.graph import _traces_only_removed_elements
from tests.render.test_views import design  # noqa: F401  (fixture)


@pytest.mark.req("ENV-31")
def test_a_removed_class_is_found_after_a_long_header(design):
    """Room booking 2026-12-12 (CR-006): the class line was on line 41; only the first 400 characters were read."""
    header = '"""' + "A long module docstring. " * 40 + '"""\n\n' + "from app.x import Y\n" * 10
    gone = header + "\n\nclass StudyRoomService:  # trace: CLS-999\n    pass\n"
    assert _traces_only_removed_elements(gone, design)


@pytest.mark.req("ENV-31")
def test_a_module_of_an_existing_class_is_kept(design):
    cid = next(iter(design.classes))
    assert not _traces_only_removed_elements(f"class Kept:  # trace: {cid}\n    pass\n", design)
    assert not _traces_only_removed_elements("_HELPER = 1\n", design)  # no class trace: not ours to remove


@pytest.mark.req("ENV-31")
def test_a_module_that_also_holds_a_helper_is_kept(design):
    """A function or constant next to the removed class may still be imported by another file."""
    gone = "class StudyRoomService:  # trace: CLS-999\n    pass\n"
    assert not _traces_only_removed_elements(gone + "\ndef slot_of(t):\n    return t\n", design)
    assert not _traces_only_removed_elements(gone + "\nMAX_HOURS = 2\n", design)
    assert not _traces_only_removed_elements(gone + "\nclass Helper:\n    pass\n", design)
