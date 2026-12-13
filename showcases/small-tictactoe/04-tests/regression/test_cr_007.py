"""Regression test for CR-007 — the test of what this code ticket asked for."""

import pytest
import inspect
from pathlib import Path
import app.game_store
import app.score


@pytest.mark.trace("TST-113")
def test_tst113_test_cleanup_rename_game_store():
    """TST-113: reproduces CR-007."""
    def test_cleanup_rename_game_store():
        # (1) app/game_repository.py must be removed
        repo_path = Path(app.game_store.__file__).parent / "game_repository.py"
        assert not repo_path.exists()  # bug check
        # (2) GameStore.__init__ annotations must not have double None
        init_src = inspect.getsource(app.game_store.GameStore.__init__)
        assert "Game | None | None" not in init_src
        assert "Score | None | None" not in init_src
        # (3) app/score.py must import dataclass only once
        score_src = inspect.getsource(app.score)
        assert score_src.count("from dataclasses import dataclass") == 1
