"""The CodeAgent writes the whole class file as plain Python; the parser holds it to the design.

Room booking run 2026-12-05 (DeepSeek): method bodies sent one by one inside JSON came back with a flush first
line and the rest indented, and `Equipment.is_valid` stayed a stub. A whole file is ordinary Python; what the
design fixes (class, signatures, trace comments) is checked afterwards instead of being the only thing the model
may not touch."""
import json

import pytest

from env.adapters.python import PythonAdapter
from env.agents.code import CodeAgent
from env.consistency.drift import detect_drift
from env.llm.transport import Completion
from tests.fakes import scripted_llm
from tests.render.test_views import design  # noqa: F401  (fixture)

BOOKING_FILE = '''"""Booking."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

CANCEL_BEFORE = timedelta(hours=24)


def _too_late(start: datetime, now: datetime) -> bool:
    return start - now < CANCEL_BEFORE


@dataclass
class Booking:
    start: datetime
    end: datetime
    status: object
    room: object

    def cancel(self, now: datetime) -> bool:
        """Cancel if early enough."""
        if _too_late(self.start, now):
            return False
        from app.booking_status import BookingStatus
        self.status = BookingStatus.CANCELLED
        return True
'''

SERVICE_FILE = '''from datetime import datetime, timedelta

from app.booking import Booking
from app.booking_status import BookingStatus


class BookingService:
    def book(self, room, start: datetime, end: datetime) -> Booking:
        self._check_length(start, end)
        b = Booking(start=start, end=end, status=BookingStatus.ACTIVE, room=room)
        self._bookings = getattr(self, "_bookings", []) + [b]
        return b

    def list_bookings(self) -> list[Booking]:
        return list(getattr(self, "_bookings", []))

    def _check_length(self, start, end):
        if end - start > timedelta(hours=2):
            raise ValueError("a booking lasts at most 2 h")
'''

# breaks the rules: a public method and a public function the design does not have, a forbidden import,
# a renamed parameter, and list_bookings left out
SERVICE_BAD = '''import requests
from datetime import timedelta

from app.booking import Booking


def helper():
    return 1


class BookingService:
    def book(self, room, begin, end) -> Booking:
        return Booking(start=begin, end=end, status=None, room=room)

    def fly_to_moon(self):
        return 1
'''


class Files:
    """Answers the whole-app prompt (ADR 0035); `service` is a list of BookingService files given in turn."""

    def __init__(self, service, booking=BOOKING_FILE):
        self.service, self.booking, self.calls = list(service), booking, []

    def complete(self, model, messages, temperature, json_mode, reasoning=None):
        user = messages[1]["content"]
        self.calls.append(user)
        text = self.service.pop(0) if len(self.service) > 1 else self.service[0]
        files = [{"path": "app/booking_service.py", "content": text}]
        if "CHANGE" not in user:
            files += [{"path": "app/booking.py", "content": self.booking}, {"path": "app/main.py", "content": MAIN}]
        return Completion(json.dumps({"kind": "cli", "run": "python -m app.main", "files": files}), 10, 10)


MAIN = "# trace: CMP-001\nimport argparse\n\n\ndef main():\n    argparse.ArgumentParser().parse_args()\n"


def generate(design, tmp_path, transport):
    llm, _ = scripted_llm(tmp_path, {})
    llm._transport = transport
    return CodeAgent(llm).generate(design)


def check(design, files, root):
    for p, c in files.items():
        (root / p).parent.mkdir(parents=True, exist_ok=True)
        (root / p).write_text(c)
    a = PythonAdapter()
    assert a.check(root).ok
    assert detect_drift(design, a.extract_structure(root)) == [], "the design's structure and traces stay"


@pytest.mark.req("ENV-30", "ENV-31")
def test_a_whole_file_keeps_its_bodies_helpers_and_imports_and_the_design_structure(design, tmp_path):
    out = generate(design, tmp_path, Files([SERVICE_FILE]))
    check(design, out.files, tmp_path / "code")
    booking, service = out.files["app/booking.py"], out.files["app/booking_service.py"]
    assert "# trace: OP-001" in booking and "# trace: ATT-003" in booking, "trace comments come from the design"
    assert "CANCEL_BEFORE = timedelta(hours=24)" in booking and "def _too_late(" in booking
    assert "if _too_late(self.start, now):" in booking
    assert "def _check_length(self, start, end)" in service and "raise ValueError" in service
    assert not [w for w in out.warnings if "BookingService" in w or "Booking:" in w], out.warnings


@pytest.mark.req("ENV-30", "ENV-31", "ENV-05")
def test_a_file_that_leaves_the_design_is_sent_back_once_with_every_problem(design, tmp_path):
    t = Files([SERVICE_BAD, SERVICE_FILE])
    out = generate(design, tmp_path, t)
    retry = t.calls[1]
    for problem in ("fly_to_moon", "helper", "requests", "list_bookings", "begin"):
        assert problem in retry, problem
    assert "def _check_length" in out.files["app/booking_service.py"], "the corrected file is used"
    assert not [w for w in out.warnings if "BookingService" in w], out.warnings


@pytest.mark.req("ENV-30", "ENV-31", "ENV-05")
def test_what_is_still_outside_the_design_after_the_retry_is_dropped_and_said(design, tmp_path):
    out = generate(design, tmp_path, Files([SERVICE_BAD]))
    check(design, out.files, tmp_path / "code")
    service, w = out.files["app/booking_service.py"], " | ".join(out.warnings)
    assert "fly_to_moon" not in service and "def helper" not in service and "import requests" not in service
    assert "requests" in w, "a forbidden import is dropped and said"
    gaps = " | ".join(out.design_gaps)
    assert "fly_to_moon" in gaps and "signature" in gaps, "what needs the design goes upstream (ADR 0035)"
    assert "# trace: OP-002" in service and "def book(self, room: Room, start: datetime" in service, \
        "a renamed parameter never changes the designed signature"


@pytest.mark.req("ENV-30", "ENV-05")
def test_a_file_that_does_not_parse_leaves_the_skeleton_and_says_why(design, tmp_path):
    out = generate(design, tmp_path, Files(["class BookingService:\n    def book(self\n"]))
    check(design, out.files, tmp_path / "code")
    assert "not valid Python" in " | ".join(out.warnings)


@pytest.mark.req("ENV-30", "ENV-31")
def test_a_change_as_a_whole_file_keeps_the_methods_it_leaves_alone(design, tmp_path):
    a = PythonAdapter()
    current = a.scaffold(design)["app/booking_service.py"]
    current = a.replace_body(current, "BookingService.book", "return 'working book'")
    current = a.replace_body(current, "BookingService.list_bookings", "return ['working list']")
    changed = current.replace("return ['working list']", "return ['fixed list']")
    llm, _ = scripted_llm(tmp_path, {})
    llm._transport = Files([changed])
    out = CodeAgent(llm).change(design, {**a.scaffold(design), "app/booking_service.py": current}, "Fix list_bookings")
    source = out.files["app/booking_service.py"]
    assert "return ['fixed list']" in source and "return 'working book'" in source and not out.warnings


@pytest.mark.req("ENV-31", "ENV-41")
def test_a_constructor_the_current_file_lacks_is_added_not_refused(design):
    """Club lending run 16: SessionStore had no __init__; the repair added one and the merge refused it
    ("SessionStore.__init__ not found"), so 42 tests kept failing and every repair round was turned away."""
    from env.agents.code import merge_class_file
    agent = CodeAgent(None)
    cid = next(k for k, c in design.classes.items() if c.name == "BookingService")
    base = PythonAdapter().scaffold(design)[PythonAdapter().module_of(design, cid)]
    assert "def __init__" not in base, "the fixture class has no designed constructor"
    fixed = base.replace("class BookingService:", "class BookingService:\n    def __init__(self):\n"
                         "        self._bookings = []\n", 1)
    out, problems = merge_class_file(agent.adapter, design, cid, base, fixed, False, agent._constructor)
    assert not [p for p in problems if "__init__" in p], problems
    assert "def __init__(self)" in out and "self._bookings = []" in out
    compile(out, "x.py", "exec")


@pytest.mark.req("ENV-31", "ENV-41")
def test_a_class_constant_and_a_private_class_field_the_file_adds_are_kept(design):
    """Room booking film: PageRenderer.TIME_SLOTS was allowed by the merge but never copied into the class, so the
    app failed to import (AttributeError) and no fix call could ever get it past the merge."""
    from env.agents.code import merge_class_file
    agent = CodeAgent(None)
    cid = next(k for k, c in design.classes.items() if c.name == "BookingService")
    base = PythonAdapter().scaffold(design)[PythonAdapter().module_of(design, cid)]
    fixed = base.replace("class BookingService:", 'class BookingService:\n    TIME_SLOTS = ["08:00", "09:00"]\n'
                         "    _cache: dict = {}\n", 1)
    out, problems = merge_class_file(agent.adapter, design, cid, base, fixed, False, agent._constructor)
    assert not problems, problems
    assert 'TIME_SLOTS = ["08:00", "09:00"]' in out and "_cache: dict = {}" in out
    ns: dict = {}
    exec(compile(out, "x.py", "exec"), ns)  # noqa: S102 — generated fixture code, checked: the constant is on the class
    assert ns["BookingService"].TIME_SLOTS == ["08:00", "09:00"]
    again, _ = merge_class_file(agent.adapter, design, cid, base, out, False, agent._constructor)
    assert again.count("TIME_SLOTS =") == 1, "merging twice does not duplicate it"


@pytest.mark.req("ENV-31", "ENV-41")
def test_the_merge_never_drops_code_silently(design):
    """Whatever the agent writes is either in the merged file or refused with a reason — never just gone
    (room booking film: PageRenderer.TIME_SLOTS vanished without a word)."""
    from env.agents.code import merge_class_file
    agent = CodeAgent(None)
    cid = next(k for k, c in design.classes.items() if c.name == "BookingService")
    base = PythonAdapter().scaffold(design)[PythonAdapter().module_of(design, cid)]
    fixed = base.replace("class BookingService:", (
        "import logging\n_log = logging.getLogger(__name__)\nlogging.captureWarnings(True)\n"
        "try:\n    import zoneinfo as _zi\nexcept ImportError:  # pragma: no cover\n    _zi = None\n\n\n"
        "class BookingService:\n"
        "    class _Limits:\n        MAX = 2\n"
        "    if True:\n        _FLAG = 1\n"), 1)
    out, problems = merge_class_file(agent.adapter, design, cid, base, fixed, False, agent._constructor)
    assert not problems, problems
    for kept in ("logging.captureWarnings(True)", "import zoneinfo as _zi", "class _Limits:", "_FLAG = 1"):
        assert kept in out, kept
    ns: dict = {}
    exec(compile(out, "x.py", "exec"), ns)  # noqa: S102 — fixture code
    assert ns["BookingService"]._Limits.MAX == 2


@pytest.mark.req("ENV-31", "ENV-41")
def test_a_name_lost_in_the_merge_is_reported_not_hidden(design, monkeypatch):
    """The safety net: if a merge step ever loses a name, it becomes a problem the agent and the developer see."""
    import env.agents.code as code
    agent = CodeAgent(None)
    cid = next(k for k, c in design.classes.items() if c.name == "BookingService")
    base = PythonAdapter().scaffold(design)[PythonAdapter().module_of(design, cid)]
    fixed = base.replace("class BookingService:", "class BookingService:\n    LIMIT = 3\n", 1)
    monkeypatch.setattr(code, "_with_class_lines", lambda source, cls, lines: source)  # simulate a lossy step
    _, problems = code.merge_class_file(agent.adapter, design, cid, base, fixed, False, agent._constructor)
    assert any("LIMIT" in p and "lost" in p for p in problems), problems


@pytest.mark.req("ENV-31", "ENV-41")
def test_a_default_the_agent_gives_a_designed_field_is_kept_with_its_trace(design):
    from env.agents.code import merge_class_file
    agent = CodeAgent(None)
    cid, c = next((k, c) for k, c in design.classes.items() if c.attributes)
    base = PythonAdapter().scaffold(design)[PythonAdapter().module_of(design, cid)]
    att = c.attributes[0]
    line = next(x for x in base.splitlines() if x.strip().startswith(f"{att.name}:") and att.id in x)
    fixed = base.replace(line, line.split("#")[0].rstrip() + " = None")
    out, problems = merge_class_file(agent.adapter, design, cid, base, fixed, False, agent._constructor)
    kept = next(x for x in out.splitlines() if x.strip().startswith(f"{att.name}:"))
    assert "= None" in kept and att.id in kept and not problems, (kept, problems)
    # a later change of that default is kept too (tic-tac-toe 2026-12-12: the old default came back four times)
    again = out.replace(kept, kept.split("#")[0].rstrip().replace("= None", "= field(default_factory=list)")
                        + "  # trace: " + att.id)
    out2, problems = merge_class_file(agent.adapter, design, cid, out, again.replace(f"# trace: {att.id}", ""), False,
                                      agent._constructor)
    kept2 = next(x for x in out2.splitlines() if x.strip().startswith(f"{att.name}:"))
    assert "default_factory=list" in kept2 and att.id in kept2 and "None" not in kept2, kept2


class FilesWithDb(Files):
    """The whole app plus a module no class owns (room booking CR-007: `app/db.py` was dropped, nothing imported)."""

    def complete(self, model, messages, temperature, json_mode, reasoning=None):
        c = super().complete(model, messages, temperature, json_mode, reasoning)
        data = json.loads(c.text)
        data["files"].append({"path": "app/db.py", "content": "import sqlite3\n\n\ndef connect():\n"
                                                              "    return sqlite3.connect(':memory:')\n"})
        return Completion(json.dumps(data), 10, 10)


@pytest.mark.req("ENV-30", "ENV-05")
def test_a_new_module_inside_app_is_written_and_said(design, tmp_path):
    out = generate(design, tmp_path, FilesWithDb([SERVICE_FILE]))
    assert "def connect()" in out.files.get("app/db.py", "")
    assert any("app/db.py" in w and "not in the design" in w for w in out.warnings), out.warnings


@pytest.mark.req("ENV-31", "ENV-41")
def test_an_import_the_agent_left_out_of_a_change_does_not_come_back(design):
    """Room booking 2026-12-12 (CR-006): the agent's answer no longer imported the removed StudyRoomService, but the
    merge started from the current file and kept its import, so the app could not import however often the agent
    was asked. An `app.` import the answer leaves out and nothing uses goes; one that is still used stays."""
    from env.agents.code import merge_class_file
    agent = CodeAgent(None)
    cid = next(k for k, c in design.classes.items() if c.name == "BookingService")
    answer = PythonAdapter().scaffold(design)[PythonAdapter().module_of(design, cid)]
    current = answer.replace("class BookingService:", "from app.gone import OldService\n"
                             "from app.kept import Helper\n\n_H = Helper\n\n\nclass BookingService:", 1)
    out, problems = merge_class_file(agent.adapter, design, cid, current, answer, False, agent._constructor)
    assert "from app.gone import OldService" not in out
    assert "from app.kept import Helper" in out  # still used by _H


@pytest.mark.req("ENV-31")
def test_a_merged_file_that_does_not_parse_is_left_to_the_syntax_check():
    from env.agents.code import _without_stale_imports
    broken = "from app.x import X\ndef f(:\n    pass\n"
    assert _without_stale_imports(broken, []) == broken


@pytest.mark.req("ENV-31", "ENV-41")
def test_a_merged_file_imports_each_name_once():
    """Tic-tac-toe rerun 2026-12-13 (CR-007, an import clean-up): the agent wrote the three modules clean, the merge
    started from the current files and kept their old header, so the duplicates, the empty `if TYPE_CHECKING: pass`
    and the import of the renamed-away app.game_repository came back after every repair call."""
    from env.agents.code import _without_stale_imports
    current = (
        "from __future__ import annotations\n\nfrom typing import TYPE_CHECKING\n"
        "from app.score import Score\nfrom app.game_store import GameStore\n\n"
        "if TYPE_CHECKING:\n    from app.game import Game\n    from app.score import Score\n\n"
        "if TYPE_CHECKING:\n    from app.game import Game\n    from app.game_repository import GameRepository\n\n"
        "if TYPE_CHECKING:\n    pass\n\n\n"
        "class GameService:\n    def __init__(self, score: Score, store: GameStore) -> None:\n        self.game: Game | None = None\n")
    out = _without_stale_imports(current, ["from app.score import Score", "from app.game_store import GameStore"])
    assert out.count("import Score") == 1 and out.count("import GameStore") == 1, out
    assert out.count("from app.game import Game") == 1, out          # one TYPE_CHECKING import, used in an annotation
    assert "game_repository" not in out and "pass" not in out, out   # unused, and the block left empty
    assert out.count("if TYPE_CHECKING:") == 1, out
    compile(out, "game_service.py", "exec")
