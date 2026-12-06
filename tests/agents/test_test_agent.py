"""TestAgent (ADR 0025): one prompt per case kind, chunked, parallel; tests grouped per requirement module."""

import re

import pytest

from env.agents.test import CHUNK, CONFTEST, write_test_files
from env.agents.test import TestAgent as Agent  # not collected by pytest
from env.testing.derive import PlannedCase, TestPlan
from env.testing.runner import run_tests
from tests.fakes import scripted_llm
from tests.testing.test_derive import _model


def _cases_in(messages) -> int:
    return len(re.findall(r"^\d+: \(", messages[1]["content"], re.M))


def _all_cases(messages):
    """Writes one passing test for every planned case of the call."""
    return {"imports": [], "tests": [{"case": i, "name": f"case {i}", "body": "assert True"}
                                     for i in range(_cases_in(messages))]}


@pytest.mark.req("ENV-40")
def test_each_case_kind_has_its_prompt_and_large_plans_are_chunked(tmp_path):
    m = _model()
    many = [PlannedCase("REQ-002", "AC-001", "Given …", "boundary") for _ in range(CHUNK + 3)]
    plan = TestPlan({"REQ-001": _plan(m)["REQ-001"], "REQ-002": many},
                    untested=["REQ-009"])
    llm, t = scripted_llm(tmp_path, {p: [_all_cases] for p in ("test.cases", "test.unit", "test.scenario")})
    b = Agent(llm).generate(m, plan)
    asked = sorted((c["prompt"], _cases_in(c["messages"])) for c in t.calls)
    assert asked == sorted([("test.unit", 1), ("test.scenario", 1), ("test.cases", CHUNK), ("test.cases", 3)]), \
        "one call per requirement and kind, at most CHUNK cases each"
    assert len(b.functions) == 2 + CHUNK + 3, "every planned case got its test, across the chunks"
    adds = [op.fields for op in b.patch.ops if op.op == "add"]
    unit = next(f for f in adds if f["technique"] == "happy path")
    assert unit["level"] == "unit" and unit["verifies"] == ["REQ-001", "OP-001", "CLS-001"]
    scen = next(f for f in adds if f["technique"] == "scenario")
    assert scen["level"] == "scenario" and scen["verifies"][:2] == ["REQ-001", "SEQ-001"]
    assert {op.fields["target"] for op in b.patch.ops if op.op == "link"} == {"REQ-001", "REQ-002"}, \
        "trace links stay TST → REQ: one module per requirement"
    assert set(b.module_of.values()) == {"REQ-001", "REQ-002"}
    assert any("REQ-009: no test could be planned" in w for w in b.warnings), "untested is reported"
    prompt = next(c for c in t.calls if c["prompt"] == "test.unit")["messages"][1]["content"]
    assert "TaskService.add(title: str) -> Task" in prompt and "Check: Unit test of" in prompt


def _plan(m):
    from env.testing.derive import derive_test_plan
    return derive_test_plan(m)


@pytest.mark.req("ENV-40")
def test_a_requirement_whose_tests_all_went_missing_is_reported(tmp_path):
    m = _model()
    llm, _ = scripted_llm(tmp_path, {p: [{"imports": [], "tests": []}] for p in ("test.cases", "test.unit",
                                                                                 "test.scenario")})
    b = Agent(llm).generate(m, _plan(m))
    assert any(w.startswith("REQ-001: no test written for its") and "untested" in w for w in b.warnings)


@pytest.mark.req("ENV-40", "ENV-41")
def test_system_tests_get_a_fresh_web_app_per_test(tmp_path):
    """The `client` fixture of the generated conftest: a TestClient on app.main:app, state never leaks."""
    (tmp_path / "03-code" / "app").mkdir(parents=True)
    (tmp_path / "03-code" / "app" / "__init__.py").write_text("")
    (tmp_path / "03-code" / "app" / "main.py").write_text(
        "from fastapi import FastAPI\n\napp = FastAPI()\nTASKS = []\n\n\n"
        "@app.post('/tasks', status_code=201)\ndef add(title: str):\n    TASKS.append(title)\n    return TASKS\n\n\n"
        "@app.get('/tasks')\ndef tasks():\n    return TASKS\n")
    (tmp_path / "04-tests").mkdir()
    (tmp_path / "04-tests" / "conftest.py").write_text(CONFTEST)
    body = "    r = client.post('/tasks', params={'title': 'Milk'})\n    assert r.status_code == 201\n" \
           "    assert client.get('/tasks').json() == ['Milk']\n"
    (tmp_path / "04-tests" / "test_req_001.py").write_text(
        f"def test_tst001_add(client):\n{body}\n\ndef test_tst002_add_again(client):\n{body}")
    run = run_tests(tmp_path)
    assert [(c.tst, c.outcome) for c in run.cases] == [("TST-001", "passed"), ("TST-002", "passed")], run.output


@pytest.mark.req("ENV-40", "ENV-41")
def test_a_second_browser_is_another_user_of_the_same_app(tmp_path):
    """Room booking 2026-12-06: the controller kept ONE session for the whole server — a browser that never logged
    in saw the last user's bookings and got staff rights. With one client per test no test could see it."""
    (tmp_path / "03-code" / "app").mkdir(parents=True)
    (tmp_path / "03-code" / "app" / "__init__.py").write_text("")
    (tmp_path / "03-code" / "app" / "main.py").write_text(
        "from fastapi import FastAPI, Form, Request, Response\n\napp = FastAPI()\nUSERS = {}\n\n\n"
        "@app.post('/login')\ndef login(response: Response, name: str = Form()):\n"
        "    USERS[name] = name\n    response.set_cookie('who', name)\n    return {}\n\n\n"
        "@app.get('/me')\ndef me(request: Request):\n    return {'who': USERS.get(request.cookies.get('who'))}\n")
    (tmp_path / "04-tests").mkdir()
    (tmp_path / "04-tests" / "conftest.py").write_text(CONFTEST)
    (tmp_path / "04-tests" / "test_req_001.py").write_text(
        "def test_tst001_two_users(client, other_client):\n"
        "    client.post('/login', data={'name': 'alice'})\n"
        "    other_client.post('/login', data={'name': 'bob'})\n"
        "    assert client.get('/me').json() == {'who': 'alice'}\n"
        "    assert other_client.get('/me').json() == {'who': 'bob'}, 'its own cookies, the same app'\n")
    run = run_tests(tmp_path)
    assert [(c.tst, c.outcome) for c in run.cases] == [("TST-001", "passed")], run.output


@pytest.mark.req("ENV-40")
def test_a_body_using_the_client_fixture_requests_it(tmp_path):
    from env.artefacts.model import ProjectModel, Requirement, TestCase
    from env.agents.test import TestBuild
    from env.artefacts.ops import ModelPatch
    m = ProjectModel.empty("x")
    m.requirements["REQ-001"] = Requirement(id="REQ-001", name="r", kind="functional")
    m.tests["TST-001"] = TestCase(id="TST-001", name="t", verifies=["REQ-001", "UC-001"], level="integration")
    llm, t = scripted_llm(tmp_path, {"test.system": [{"imports": [], "tests": [
        {"case": 0, "name": "adds", "body": "assert client.get('/tasks').status_code == 200"}]}]})
    plan = TestPlan({"REQ-001": [PlannedCase("REQ-001", "UC-001", "UC-001 Add task, main flow: …", "system", "system",
                                             "integration", context="GET /tasks  ()")]})
    b = Agent(llm).generate(m, plan)
    assert list(b.fixtures.values()) == [["client"]]
    src = write_test_files(TestBuild(ModelPatch(agent="a", phase="P5", ops=[]), functions={"$t": ("adds", "    assert client")},
                                     module_of={"$t": "REQ-001"}, fixtures={"$t": ["client"]}),
                           {"$t": "TST-001"}, m)["04-tests/test_req_001.py"]
    assert "def test_tst001_adds(client):" in src
    assert "GET /tasks  ()" in t.calls[0]["messages"][1]["content"], "the routes are in the prompt"


@pytest.mark.req("ENV-40")
def test_undefined_names_are_imported_or_the_test_is_dropped(tmp_path):
    """Live to-do run: `NameError: name 'inspect' is not defined` and `... 'app_pkg' ...` — test bugs, not app bugs."""
    from env.agents.test import check_names
    assert check_names("    assert inspect.isclass(Task)", ["from app.task import Task"]) == (["import inspect"], [])
    # room booking 2026-12-05: a test that made a random name was dropped instead of getting its import
    assert check_names("    name = random.choice('ab')", []) == (["import random"], [])
    assert check_names("    assert app_pkg.main", []) == ([], ["app_pkg"]), "not a module the tests may import"
    assert check_names("    x = [t for t in range(3)]\n    with pytest.raises(ValueError) as e:\n        int('a')\n"
                       "    assert x and e and tmp_path", []) == ([], []), "own bindings, pytest, fixtures, builtins"
    m = _model()
    llm, _ = scripted_llm(tmp_path, {"test.cases": [{"imports": ["from app.task import Task"], "tests": [
        {"case": 0, "name": "is a class", "body": "assert inspect.isclass(Task)"},
        {"case": 1, "name": "uses a ghost", "body": "assert app_pkg.main is not None"}]}],
        "test.unit": [{"imports": [], "tests": []}], "test.scenario": [{"imports": [], "tests": []}]})
    b = Agent(llm).generate(m, _plan(m))
    assert "import inspect" in b.imports["REQ-002"] and "from app.task import Task" in b.imports["REQ-002"]
    assert [slug for slug, _ in b.functions.values()] == ["is_a_class"]
    assert any("'uses a ghost' uses undefined name(s) app_pkg — dropped" in w for w in b.warnings)


@pytest.mark.req("ENV-40")
def test_imports_that_bind_the_same_name_differently_stay_inside_their_own_tests():
    """Live run 2026-12-02 (7th): one call of a requirement imported `from datetime import datetime`, another
    `import datetime`; merged into one module header the later one won and 6 correct tests failed with
    "isinstance() arg 2 must be a type" / "module 'datetime' has no attribute 'fromisoformat'"."""
    from env.agents.test import merge_imports
    module = ["from datetime import datetime", "import json"]
    added, local = merge_imports(module, ["import datetime", "import json", "import os", "from app.task import Task"])
    assert added == ["import os", "from app.task import Task"]
    assert local == ["import datetime"], "kept for the tests of the call that wrote it"
    assert module == ["from datetime import datetime", "import json", "import os", "from app.task import Task"]
    body = "    import datetime\n    assert datetime.datetime.fromisoformat('2024-01-01')"
    ns: dict = {}
    exec("\n".join(module[:3]) + "\ndef t():\n" + body + "\nt()\nassert isinstance(datetime(2024, 1, 1), datetime)", ns)


@pytest.mark.req("ENV-40", "ENV-42")
def test_an_assertion_the_design_contradicts_never_reaches_the_test_module(tmp_path):
    """Live run 2026-12-03: `assert service.log is None` (the design: `log: ExpenseLog`) failed whatever the code
    did. The assertion is removed; a test that checks nothing else is dropped. Both are reported."""
    from env.artefacts.model import Attribute, TypeRef
    m = _model()
    m.classes["CLS-001"].attributes = [Attribute(id="ATT-001", name="store", type=TypeRef(name="Store", ref="CLS-002"))]
    llm, _ = scripted_llm(tmp_path, {"test.cases": [{"imports": ["from app.task_service import TaskService"], "tests": [
        {"case": 0, "name": "adds", "body": "s = TaskService()\nassert s.store is None\nassert s is not None"},
        {"case": 1, "name": "only a wrong check", "body": "s = TaskService()\nassert s.store is None"}]}],
        "test.unit": [{"imports": [], "tests": []}], "test.scenario": [{"imports": [], "tests": []}]})
    b = Agent(llm).generate(m, _plan(m))
    assert [slug for slug, _ in b.functions.values()] == ["adds"]
    body = next(iter(b.functions.values()))[1]
    assert "s.store is None" not in body and "assert s is not None" in body
    w = " | ".join(b.warnings)
    assert "'adds' asserted store is None, but the design types it as never None — the assertion was removed" in w
    assert "'only a wrong check' asserted store is None" in w and "the test is dropped" in w


@pytest.mark.req("ENV-42")
def test_a_regression_test_and_a_test_fix_see_the_http_routes(tmp_path):
    """Kaffeekasse run 2026-12-04: the regression test posted to a guessed `/tick` (the route is
    `/members/{member_id}/tick`), got a 404, and no fix of the real bug could make it pass."""
    routes = "POST /members/{member_id}/tick  form: kind"
    body = "r = client.post('/members/1/tick', data={'kind': 'MILK'})\nassert r.status_code == 200"
    llm, t = scripted_llm(tmp_path, {"test.regression": [{"name": "milk", "imports": [], "body": body}],
                                     "test.fix": [{"imports": [], "tests": []}]})
    agent = Agent(llm)
    agent.regression(_model(), "CR-009", "milk is not counted", "", None, api=routes)
    agent.fix_tests(_model(), "", "def test_x():\n    pass\n", [], "use the real route", api=routes)
    for prompt in ("test.regression", "test.fix"):
        user = next(c for c in t.calls if c["prompt"] == prompt)["messages"][1]["content"]
        assert routes in user and "never guess a URL" in user, prompt



@pytest.mark.req("ENV-40")
@pytest.mark.parametrize("body, dropped", [
    ("b = Mock(spec=Booking)\nassert b", True),
    ("with patch('app.booking_service.BookingRepository'):\n    pass", True),
    ("monkeypatch.setattr(clock, 'now', lambda: 1)\nassert True", False),
    ("with patch('app.clock.now', return_value=1):\n    pass", False),
])
def test_a_test_that_mocks_an_application_class_is_recognised(body, dropped):
    """Room booking 2026-12-05: a fake service and a Mock(spec=Booking) failed correct code; only the clock may be set."""
    from env.agents.test import DOUBLES
    assert bool(DOUBLES.search(body)) is dropped


@pytest.mark.req("ENV-40")
def test_a_bare_module_name_is_an_import_line():
    """Kaffeekasse 2026-12-05: imports ["re"] gave "import 're' not allowed in tests — dropped"."""
    from env.agents.test import ALLOWED_IMPORT, import_line
    assert import_line(" re ") == "import re" and ALLOWED_IMPORT.match(import_line("re"))
    assert import_line("from app.member import Member") == "from app.member import Member"


@pytest.mark.req("ENV-41", "ENV-40")
def test_a_failed_message_check_shows_what_the_page_says(tmp_path):
    """Room booking 2026-12-05: pytest cut the HTML after <head>; the repair never saw the message the app showed."""
    import subprocess
    import sys
    from env.agents.test import CONFTEST
    (tmp_path / "conftest.py").write_text(CONFTEST)
    (tmp_path / "test_page.py").write_text(
        "def test_page():\n"
        "    page = '<html><head><style>' + 'x{}' * 300 + '</style></head><body><p>Bookings must be in '\n"
        "    page += '30-minute steps</p></body></html>'\n"
        "    assert 'A booking may last at most 2 hours' in page\n")
    out = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(tmp_path)],
                         capture_output=True, text=True, cwd=tmp_path).stdout
    assert "the page's visible text: Bookings must be in 30-minute steps" in out, out[-1500:]


@pytest.mark.req("ENV-40")
@pytest.mark.parametrize("before, after", [
    ('monkeypatch.setattr(room_service, "now", lambda: 1)', 'monkeypatch.setattr(clock, "now", lambda: 1)'),
    ("monkeypatch.setattr('app.booking_service.now', f)", 'monkeypatch.setattr(clock, "now", f)'),
    ('monkeypatch.setattr(app.room_service, "today", f)', 'monkeypatch.setattr(clock, "today", f)'),
    ('monkeypatch.setattr(clock, "now", f)', 'monkeypatch.setattr(clock, "now", f)'),
    ('monkeypatch.setattr(svc, "limit", 3)', 'monkeypatch.setattr(svc, "limit", 3)'),
])
def test_a_time_patch_always_reaches_the_clock(before, after):
    """Room booking 2026-12-05: TST-077 set `now` on the service object; the app read the real 2026 clock."""
    from env.agents.test import use_test_clock
    assert use_test_clock(before)[0] == after


@pytest.mark.req("ENV-41", "ENV-40")
def test_the_client_fixture_keeps_the_clock_a_test_patches(tmp_path):
    """Room booking 2026-12-06: the client fixture re-imported every app module, so `clock` in the test module was a
    stale copy; its patch never reached the app, which saw the real date and refused a booking "in the past"."""
    import subprocess
    import sys
    from env.agents.test import CONFTEST
    from env.adapters.python import CLOCK
    code, tests = tmp_path / "03-code" / "app", tmp_path / "04-tests"
    code.mkdir(parents=True)
    tests.mkdir()
    (code / "__init__.py").write_text("")
    (code / "clock.py").write_text(CLOCK)
    (code / "main.py").write_text("from fastapi import FastAPI\nfrom app import clock\napp = FastAPI()\n\n"
                                  "@app.get('/now')\ndef now():\n    return {'year': clock.now().year}\n")
    (tests / "conftest.py").write_text(CONFTEST)
    (tests / "test_time.py").write_text(
        "from datetime import datetime\nfrom app import clock\n\n"
        "def test_year(monkeypatch, client):\n"
        "    monkeypatch.setattr(clock, 'now', lambda: datetime(2025, 6, 1, 8, 0))\n"
        "    assert client.get('/now').json() == {'year': 2025}\n")
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "04-tests"], cwd=tmp_path,
                       capture_output=True, text=True, env={**__import__("os").environ, "PYTHONPATH": "03-code"})
    assert "1 passed" in r.stdout, r.stdout[-1500:]
