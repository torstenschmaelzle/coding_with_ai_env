"""Regression test for CR-007 — the test of what this code ticket asked for."""

import pytest
import inspect
import app.game
import app.game_service
import app.game_controller


@pytest.mark.trace("TST-070")
def test_tst070_test_import_cleanup():
    """TST-070: reproduces CR-007."""
    violations = []

    src = inspect.getsource(app.game)
    lines = src.splitlines()
    for i, line in enumerate(lines):
        if line.strip() == "if TYPE_CHECKING:":
            if i+1 < len(lines) and lines[i+1].strip() == "pass":
                violations.append("game.py has an empty TYPE_CHECKING block")
                break
    if src.count("from app.cell import Cell") != 1:
        violations.append("game.py imports Cell more than once")
    if src.count("from app.game_status import GameStatus") != 1:
        violations.append("game.py imports GameStatus more than once")

    src = inspect.getsource(app.game_service)
    if "app.game_repository" in src:
        violations.append("game_service.py imports from missing app.game_repository")
    if src.count("if TYPE_CHECKING:") != 1:
        violations.append("game_service.py has wrong number of TYPE_CHECKING blocks")
    if src.count("from app.game import Game") != 1:
        violations.append("game_service.py imports Game more than once")
    if src.count("from app.score import Score") != 1:
        violations.append("game_service.py imports Score more than once")
    if src.count("from app.game_store import GameStore") != 1:
        violations.append("game_service.py imports GameStore more than once")

    src = inspect.getsource(app.game_controller)
    if src.count("from app.game_service import GameService") != 1:
        violations.append("game_controller.py imports GameService more than once")

    assert not violations, f"Import cleanup issues: {violations}"  # bug check
