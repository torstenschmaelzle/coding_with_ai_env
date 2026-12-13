"""Regression test for CR-010 — the test of what this code ticket asked for."""

import pytest
from pathlib import Path
import app.board_cache


@pytest.mark.trace("TST-119")
def test_tst119_no_departure_cache_mentions():
    """TST-119: reproduces CR-010."""
    app_dir = Path(app.board_cache.__file__).parent
    tests_dir = Path(__file__).parent
    files = list(app_dir.glob('*.py')) + list(tests_dir.glob('*.py'))
    files = [f for f in files if f.name != Path(__file__).name]
    mentions = [f.name for f in files if 'DepartureCache' in f.read_text()]
    assert mentions == []  # bug check
