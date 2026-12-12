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


GENERATED = '''"""GameRepository: Keeps the one game and the one score in server memory."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.game import Game
    from app.score import Score


class GameRepository:  # trace: CLS-999
    """Keeps the one game and the one score in server memory."""

    def __init__(self, game: Game | None = None) -> None:
        self.game = game  # trace: ATT-006
'''


@pytest.mark.req("ENV-31")
def test_a_generated_module_with_its_type_checking_imports_is_removed(design):
    """Tic-tac-toe rerun 2026-12-12 (CR-006, rename GameRepository → GameStore): every generated module has an
    `if TYPE_CHECKING:` import block; it counted as "other code", the old module stayed and P4 showed 7 stale traces
    that no developer action could clear."""
    assert _traces_only_removed_elements(GENERATED, design)


@pytest.mark.req("ENV-31")
def test_a_type_checking_block_with_more_than_imports_is_kept(design):
    odd = GENERATED.replace("    from app.score import Score\n", "    from app.score import Score\n    LIMIT = 3\n")
    assert not _traces_only_removed_elements(odd, design)


@pytest.mark.req("ENV-31")
def test_the_files_that_import_a_removed_module_are_found(tmp_path):
    """The importers of a removed module are changed in the same pass, or they keep importing a file that is gone."""
    from env.orchestrator.graph import importers_of
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "game_service.py").write_text(
        "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from app.game_repository import GameRepository\n")
    (tmp_path / "app" / "main.py").write_text("import app.game_repository as repo\n")
    (tmp_path / "app" / "game.py").write_text("from app.game_store import GameStore\n")
    assert importers_of(tmp_path, ["app/game_repository.py"]) == ["app/game_service.py", "app/main.py"]


@pytest.mark.req("ENV-31", "ENV-60")
def test_a_test_that_imports_what_the_code_no_longer_has_is_found(tmp_path):
    """Room booking rerun 2026-12-12 (CR-005): a refinement split StudyRoomService; the bug's regression test still
    imported it and the repair put the class back. Such an import is found so the test is written again."""
    from env.orchestrator.graph import stale_imports
    app = tmp_path / "code" / "app"
    app.mkdir(parents=True)
    (app / "__init__.py").write_text("")
    (app / "booking_service.py").write_text(
        "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from app.room import Room\n"
        "MAX = 2\n\n\nclass BookingService:\n    pass\n\n\ndef helper():\n    pass\n")
    test = tmp_path / "test_cr_004.py"
    test.write_text("from app.study_room_service import StudyRoomService\n"
                    "from app.booking_service import BookingService, MAX, helper, Room, Gone\n"
                    "from app import booking_service\nimport pytest\n\n\ndef test_x():\n    pass\n")
    assert stale_imports(test, tmp_path / "code") == ["app.study_room_service.StudyRoomService",
                                                      "app.booking_service.Gone"]
    test.write_text("from app.booking_service import BookingService\n")
    assert stale_imports(test, tmp_path / "code") == []
    test.write_text("this is not python (\n")
    assert stale_imports(test, tmp_path / "code") == []
