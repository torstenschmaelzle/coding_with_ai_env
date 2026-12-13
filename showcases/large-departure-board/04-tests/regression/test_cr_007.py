"""Regression test for CR-007 — the test of what this code ticket asked for."""

import pytest
import inspect
from datetime import datetime
from app.board_presenter import BoardPresenter
from app.board_snapshot import BoardSnapshot
from app.departure import Departure


@pytest.mark.trace("TST-077")
def test_tst077_presenter_uses_shared_private_helpers():
    """TST-077: reproduces CR-007."""
    presenter = BoardPresenter()
    snapshot = BoardSnapshot(
        stop_id="8506302",
        stale=False,
        station_name="St. Gallen",
        fetched_at=datetime(2030, 3, 6, 8, 0),
        departures=[
            Departure(
                line="S1",
                destination="Wil",
                scheduled_time=datetime(2030, 3, 6, 8, 5),
                countdown_minutes=5,
                platform="4",
            )
        ],
    )
    page = presenter.render_board_page("8506302", snapshot)
    data = presenter.to_json(snapshot)
    assert isinstance(page, str) and isinstance(data, dict)  # steps work
    render_src = inspect.getsource(BoardPresenter.render_board_page)
    json_src = inspect.getsource(BoardPresenter.to_json)
    private_helpers = [
        name
        for name, member in inspect.getmembers(BoardPresenter, predicate=callable)
        if name.startswith("_") and not name.startswith("__")
    ]
    shared = [name for name in private_helpers if name in render_src and name in json_src]
    assert len(shared) >= 2  # bug check
