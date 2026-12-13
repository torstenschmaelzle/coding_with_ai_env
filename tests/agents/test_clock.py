"""Every generated app reads the time through app/clock.py, so a test can set it in one place (room booking runs
2026-12-05: tests patched `datetime` in a module that bound it differently; two repair rounds argued about it)."""
import subprocess
import sys

import pytest

from env.adapters.python import CLOCK, PythonAdapter, use_clock

SERVICE = '''"""Bookings."""
from datetime import date, datetime, timedelta


class BookingService:
    def can_cancel(self, start: datetime) -> bool:
        return datetime.now() <= start - timedelta(hours=2)

    def is_today(self, day: date) -> bool:
        return day == date.today()
'''


@pytest.mark.req("ENV-30", "ENV-40")
def test_the_time_is_read_through_the_clock_and_a_test_can_set_it(tmp_path):
    app = tmp_path / "app"
    app.mkdir()
    (app / "__init__.py").write_text("")
    (app / "booking_service.py").write_text(SERVICE)
    assert use_clock(tmp_path) == ["app/booking_service.py"]
    src = (app / "booking_service.py").read_text()
    assert "clock.now() <= start" in src and "day == clock.today()" in src and "datetime.now()" not in src
    assert "from app import clock\n" in src and (app / "clock.py").read_text() == CLOCK
    assert use_clock(tmp_path) == [], "a second pass changes nothing"
    probe = ("import datetime as d\nfrom app import clock\nfrom app.booking_service import BookingService\n"
             "clock.now = lambda: d.datetime(2024, 3, 6, 8, 0)\n"
             "s = BookingService()\nassert s.can_cancel(d.datetime(2024, 3, 6, 10, 0))\n"
             "assert not s.can_cancel(d.datetime(2024, 3, 6, 9, 59))\nassert s.is_today(d.date(2024, 3, 6))\n")
    r = subprocess.run([sys.executable, "-c", probe], cwd=tmp_path, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


@pytest.mark.req("ENV-30")
def test_the_skeleton_has_the_clock_and_it_is_never_drift(tmp_path):
    from env.artefacts.model import ProjectModel
    from env.consistency.drift import detect_drift
    model = ProjectModel.model_validate({"meta": {"name": "x"}})
    files = PythonAdapter().scaffold(model)
    assert files["app/clock.py"] == CLOCK
    for rel, content in files.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(content)
    assert not detect_drift(model, PythonAdapter().extract_structure(tmp_path))


@pytest.mark.req("ENV-30", "ENV-51")
def test_every_app_also_starts_with_python_dash_m_app(tmp_path):
    from env.adapters.python import finish_code
    app = tmp_path / "app"
    app.mkdir()
    (app / "__init__.py").write_text("")
    (app / "main.py").write_text("import sys\n\nif __name__ == '__main__':\n    print('started', sys.argv[1:])\n")
    assert "app/__main__.py" in finish_code(tmp_path)
    r = subprocess.run([sys.executable, "-m", "app", "list"], cwd=tmp_path, capture_output=True, text=True)
    assert r.returncode == 0 and "started ['list']" in r.stdout, r.stderr
    assert finish_code(tmp_path) == [], "nothing more to do the second time"


@pytest.mark.req("ENV-30")
@pytest.mark.parametrize("name, description", [
    ("TaskNotFound", "Raised when a done command names an id that does not exist."),
    ("Overbooked", "Exception raised when a room is already booked."),
    ("QuotaExceeded", ""),
])
def test_a_class_the_design_raises_is_an_exception(name, description):
    from env.artefacts.model import ProjectModel
    model = ProjectModel.model_validate({"meta": {"name": "x"}, "classes": {"CLS-001": {
        "id": "CLS-001", "name": name, "description": description}}})
    src = PythonAdapter().scaffold(model)[PythonAdapter().module_of(model, "CLS-001")]
    assert f"class {name}(Exception):" in src


@pytest.mark.req("ENV-30")
def test_an_entity_that_mentions_errors_is_not_an_exception():
    from env.artefacts.model import ProjectModel
    model = ProjectModel.model_validate({"meta": {"name": "x"}, "classes": {"CLS-001": {
        "id": "CLS-001", "name": "Booking", "stereotype": "entity",
        "description": "A booking; an error is shown when it overlaps."}}})
    assert "class Booking(Exception)" not in PythonAdapter().scaffold(model)["app/booking.py"]


@pytest.mark.req("ENV-30")
def test_an_attribute_and_an_association_to_the_same_collaborator_are_one_parameter(tmp_path):
    """Room booking 2026-12-05: `def __init__(self, room_repository: ..., room_repository: ...)` — a SyntaxError in
    the skeleton that no repair could fix, because every repair starts from the same skeleton."""
    import ast
    from env.artefacts.model import ProjectModel
    from env.consistency.drift import detect_drift
    model = ProjectModel.model_validate({"meta": {"name": "x"}, "classes": {
        "CLS-001": {"id": "CLS-001", "name": "RoomRepository", "stereotype": "repository"},
        "CLS-002": {"id": "CLS-002", "name": "BookingService", "stereotype": "service", "attributes": [
            {"id": "ATT-001", "name": "room_repository", "type": {"name": "RoomRepository", "ref": "CLS-001"}}]}},
        "associations": {"ASC-001": {"id": "ASC-001", "name": "uses", "source": "CLS-002", "target": "CLS-001",
                                     "kind": "dependency"}}})
    files = PythonAdapter().scaffold(model)
    src = files["app/booking_service.py"]
    init = next(n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.FunctionDef) and n.name == "__init__")
    assert [a.arg for a in init.args.args] == ["self", "room_repository"]
    assert "# trace: ATT-001" in src, "the attribute stays traced"
    for rel, content in files.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(content)
    assert not [f for f in detect_drift(model, PythonAdapter().extract_structure(tmp_path)) if f.severity == "error"]


@pytest.mark.req("ENV-30")
def test_an_attribute_typed_as_a_collaborator_is_that_collaborator(tmp_path):
    """Tic-tac-toe 2026-12-11 (Kaffeekasse 2026-12-06 before it): `repository: GameRepository` beside a `uses`
    GameRepository gave two parameters, `repository` and `game_repository`. The CodeAgent joined them in a wrapped
    conditional that the drift check could not read. An attribute of a collaborator's type is that collaborator:
    one parameter under the attribute's name, built by default, with the attribute's trace."""
    import ast
    import subprocess
    from env.artefacts.model import ProjectModel
    from env.consistency.drift import detect_drift
    model = ProjectModel.model_validate({"meta": {"name": "x"}, "classes": {
        "CLS-001": {"id": "CLS-001", "name": "GameRepository", "stereotype": "repository"},
        "CLS-002": {"id": "CLS-002", "name": "GameService", "stereotype": "service", "attributes": [
            {"id": "ATT-007", "name": "repository", "type": {"name": "GameRepository", "ref": "CLS-001"}}]}},
        "associations": {"ASC-001": {"id": "ASC-001", "name": "uses", "source": "CLS-002", "target": "CLS-001",
                                     "kind": "dependency"}}})
    files = PythonAdapter().scaffold(model)
    src = files["app/game_service.py"]
    init = next(n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.FunctionDef) and n.name == "__init__")
    assert [a.arg for a in init.args.args] == ["self", "repository"], src
    assert "self.repository = repository if repository is not None else GameRepository()  # trace: ATT-007" in src
    for rel, content in files.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(content)
    assert not [f for f in detect_drift(model, PythonAdapter().extract_structure(tmp_path)) if f.severity == "error"]
    probe = ("from app.game_service import GameService\nfrom app.game_repository import GameRepository\n"
             "r = GameRepository()\nprint(type(GameService().repository).__name__, GameService(r).repository is r)\n")
    r = subprocess.run([sys.executable, "-c", probe], cwd=tmp_path, capture_output=True, text=True)
    assert r.stdout.splitlines() == ["GameRepository True"], r.stderr
