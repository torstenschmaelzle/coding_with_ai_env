import subprocess
from pathlib import Path

import pytest

from env.artefacts.store import ArtefactStore
from env.llm.client import LLMClient
from env.llm.config import LLMConfig
from env.orchestrator.runner import RunManager
from env.testing.runner import run_tests
from tests.fakes import DRAFT, NO_QUESTIONS
from tests.fakes_code import CodeAwareTransport
from tests.fakes_design import ALL
from tests.orchestrator.test_p1_flow import to_gate
from tests.orchestrator.test_p2_flow import approve_through


def at_p5_gate(tmp_path):
    t = CodeAwareTransport({"requirements.clarify": [NO_QUESTIONS], "requirements.draft": [DRAFT], **ALL})
    llm = LLMClient(LLMConfig(api_key="x", mode="live", cache_path=tmp_path / "llm.sqlite"), t)
    m = RunManager(tmp_path / "home", llm, phases=("P1", "P2", "P4", "P5"))
    run = m.start("Room booking", "Students book rooms.")
    approve_through(m, run, ("P1", "P2", "P4"))
    return m, run, to_gate(m, run, "P5"), t


@pytest.mark.req("ENV-40", "ENV-41", "ENV-02")
def test_tests_from_acceptance_criteria_run_and_report_per_requirement(tmp_path):
    m, run, view, t = at_p5_gate(tmp_path)
    g = view.gate
    rows = {r["id"]: r for r in g["rows"]}
    assert rows["REQ-002"]["status"] == "pass", "the 2 h limit is implemented and tested"
    assert rows["REQ-001"]["status"] == "fail", "list_bookings is still a stub — the test catches it"
    assert "NotImplementedError" in rows["REQ-001"]["tests"][0]["message"]
    assert rows["REQ-003"]["status"] == "untested", "no acceptance criteria → nothing to test, shown honestly"
    assert rows["REQ-002"]["tests"][0]["oracle"].startswith("Given a free room, when a student books 3 h")
    assert g["counts"] == {"passed": 1, "failed": 1} and g["tests"] == 2
    w = " | ".join(g["warnings"])
    assert "import 'import requests' not allowed" in w and "unknown/duplicate planned case 7" in w
    assert "duplicate planned case 0" in w and "not valid Python" in w

    root = Path(view.values["project_root"])
    src = (root / "04-tests" / "test_req_002.py").read_text()
    assert '@pytest.mark.trace("TST-002")' in src and "def test_tst002_rejects_a_3_h_booking():" in src
    assert "Given a free room, when a student books 3 h" in src, "the oracle is quoted in the test"


@pytest.mark.req("ENV-40")
def test_test_agent_never_sees_the_implementation(tmp_path):
    _, _, _, t = at_p5_gate(tmp_path)
    prompts = [c["messages"][1]["content"] for c in t.calls if c["prompt"] == "test.cases"]
    assert len(prompts) == 2, "one call per requirement with acceptance criteria"
    for p in prompts:
        assert "raise NotImplementedError" in p, "it sees the interface rendered from the design"
        assert "timedelta(hours=2)" not in p and "a booking lasts at most 2 h" not in p, "never the bodies"


@pytest.mark.req("ENV-41", "ENV-02", "ENV-12")
def test_approval_commits_tests_and_revise_regenerates(tmp_path):
    m, run, view, t = at_p5_gate(tmp_path)
    m.resume(run, {"action": "revise", "feedback": "Also test an exactly 2 h booking"})
    view = to_gate(m, run, "P5")
    assert "Also test an exactly 2 h booking" in t.calls[-1]["messages"][1]["content"]
    assert "approve" not in view.gate["options"], "REQ-001's test fails (list_bookings is a stub): not approvable"
    m.resume(run, {"action": "approve"})  # sent anyway (not through the UI): every module approved, P5 stays open
    view = to_gate(m, run, "P5")
    assert view.values["phase"] == "P5"
    failing = [x["id"] for r in view.gate["rows"] for x in r["tests"] if x["outcome"] == "failed"]
    assert failing == ["TST-001"]
    m.resume(run, {"action": "drop_test", "item": "test_req_001.py", "fields": {"test": "TST-001", "reason": ""}})
    view = to_gate(m, run, "P5")
    assert "approve" not in view.gate["options"], "no reason, nothing removed"
    m.resume(run, {"action": "drop_test", "item": "test_req_001.py",
                   "fields": {"test": "TST-001", "reason": "list_bookings is out of scope for this demo"}})
    view = to_gate(m, run, "P5")
    d = view.gate["dropped"][0]
    assert (d["id"], d["module"], d["reason"]) == ("TST-001", "test_req_001.py",
                                                   "list_bookings is out of scope for this demo")
    assert "REQ-001" in d["verifies"], "what the removed test covered stays visible"
    assert "approve" in view.gate["options"] and view.gate["counts"] == {"passed": 1}
    m.resume(run, {"action": "approve"})
    m.wait(run)
    v = m.view(run)
    assert v.values["phase"] == "P6"
    model = ArtefactStore(v.values["project_root"]).load()
    assert {tc.status for tc in model.tests.values()} == {"approved"} and list(model.tests) == ["TST-002"]
    links = {(tl.source, tl.target, tl.type) for tl in model.traces}
    assert ("TST-002", "REQ-002", "verifies") in links and not any(tl.source == "TST-001" for tl in model.traces)
    assert "TST-001" not in (Path(v.values["project_root"]) / "04-tests" / "test_req_001.py").read_text()
    files = subprocess.run(["git", "-C", v.values["project_root"], "ls-files", "04-tests"],
                           capture_output=True, text=True).stdout.split()
    assert "04-tests/conftest.py" in files and "04-tests/test_req_002.py" in files


@pytest.mark.req("ENV-41", "ENV-43", "NFR-02")
def test_runner_catches_an_injected_bug_and_hides_secrets(tmp_path, monkeypatch):
    (tmp_path / "03-code" / "app").mkdir(parents=True)
    (tmp_path / "03-code" / "app" / "__init__.py").write_text("")
    (tmp_path / "03-code" / "app" / "limit.py").write_text("def ok(hours):\n    return hours <= 2\n")
    (tmp_path / "04-tests").mkdir()
    (tmp_path / "04-tests" / "test_x.py").write_text(
        "import os\nfrom app.limit import ok\n\n"
        "def test_tst001_boundary():\n    assert ok(2) and not ok(3)\n\n"
        "def test_tst002_no_secrets():\n    assert 'OPENROUTER_API_KEY' not in os.environ\n")
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-secret")
    green = run_tests(tmp_path)
    assert [(c.tst, c.outcome) for c in green.cases] == [("TST-001", "passed"), ("TST-002", "passed")]
    (tmp_path / "03-code" / "app" / "limit.py").write_text("def ok(hours):\n    return hours < 2\n")  # mutant
    red = run_tests(tmp_path)
    assert [(c.tst, c.outcome) for c in red.cases][0] == ("TST-001", "failed")


@pytest.mark.req("ENV-41", "ENV-05")
def test_runner_works_with_a_relative_project_path_and_reports_collection_errors(tmp_path, monkeypatch):
    """Live run 2026-11-16: a relative project root made PYTHONPATH point nowhere → '8 untested'."""
    (tmp_path / "p" / "03-code" / "app").mkdir(parents=True)
    (tmp_path / "p" / "03-code" / "app" / "__init__.py").write_text("")
    (tmp_path / "p" / "04-tests").mkdir()
    (tmp_path / "p" / "04-tests" / "test_a.py").write_text("import app\n\ndef test_tst001_imports():\n    assert app\n")
    monkeypatch.chdir(tmp_path)
    assert [(c.tst, c.outcome) for c in run_tests("p").cases] == [("TST-001", "passed")]
    (tmp_path / "p" / "04-tests" / "test_b.py").write_text("import does_not_exist\n")
    broken = run_tests("p")
    assert any(c.outcome == "error" and "test_b" in c.name + c.message for c in broken.cases), "never shown as untested"
    assert ("TST-001", "passed") in [(c.tst, c.outcome) for c in broken.cases], "the other module still runs"


@pytest.mark.req("ENV-40")
def test_fixtures_used_in_a_body_become_parameters():
    from env.agents.test import ALLOWED_IMPORT, TestBuild, write_test_files
    from env.artefacts.model import ProjectModel, Requirement, TestCase
    from env.artefacts.ops import ModelPatch
    m = ProjectModel.empty("x")
    m.requirements["REQ-001"] = Requirement(id="REQ-001", name="r", kind="functional")
    m.tests["TST-001"] = TestCase(id="TST-001", name="t", verifies=["REQ-001"], oracle_quote="Given …")
    b = TestBuild(ModelPatch(agent="a", phase="P5", ops=[]), functions={"$t": ("saves", "    p = tmp_path / 'x'\n    assert p")},
                  module_of={"$t": "REQ-001"}, fixtures={"$t": ["tmp_path"]})
    src = write_test_files(b, {"$t": "TST-001"}, m)["04-tests/test_req_001.py"]
    assert "def test_tst001_saves(tmp_path):" in src
    assert ALLOWED_IMPORT.match("import os") and ALLOWED_IMPORT.match("from io import StringIO")
    assert not ALLOWED_IMPORT.match("import requests") and not ALLOWED_IMPORT.match("from socket import socket")


@pytest.mark.req("ENV-40")
@pytest.mark.parametrize("line", ["import app.booking_service", "import app.booking_service as bs",
                                  "import datetime as dt", "import app.booking as b, datetime as dt",
                                  "from app.booking import Booking as B"])
def test_module_and_aliased_imports_of_the_app_and_the_stdlib_are_allowed(line):
    """Room booking run 2026-12-05 (DeepSeek): `import app.booking_service as bs` was dropped, and every test that
    froze the clock with `monkeypatch.setattr(bs, "datetime", ...)` failed with a NameError."""
    from env.agents.test import ALLOWED_IMPORT
    assert ALLOWED_IMPORT.match(line)


@pytest.mark.req("ENV-40")
@pytest.mark.parametrize("line", ["import requests as r", "import appx", "import app_other.x", "import socket as s",
                                  "import datetime as dt, requests"])
def test_other_imports_stay_refused_with_or_without_an_alias(line):
    from env.agents.test import ALLOWED_IMPORT
    assert not ALLOWED_IMPORT.match(line)


@pytest.mark.req("ENV-02", "ENV-40")
def test_test_modules_are_reviewed_one_per_requirement(tmp_path):
    m, run, view, _ = at_p5_gate(tmp_path)
    items = [i for i in view.gate["items"] if not i["key"].startswith("03-code/")]  # code files: own group
    assert [(i["key"], i["requirement"]) for i in items] == [
        ("test_req_001.py", "REQ-001"), ("test_req_002.py", "REQ-002"), ("conftest.py", None)]
    for i in items:
        m.resume(run, {"action": "approve_item", "item": i["key"]})
        m.wait(run)
    assert m.view(run).values["phase"] == "P5", "every module approved, but REQ-001's test fails: P5 stays open"
    m.resume(run, {"action": "drop_test", "item": "test_req_001.py",
                   "fields": {"test": "TST-001", "reason": "out of scope"}})
    view = to_gate(m, run, "P5")
    m.resume(run, {"action": "approve_item", "item": "test_req_001.py"})  # changed by the removal: approved again
    m.wait(run)
    assert m.view(run).values["phase"] == "P6", "green and every module approved: the phase closes"


@pytest.mark.req("ENV-40", "ENV-41", "ENV-12")
def test_a_change_request_rewrites_only_that_requirements_tests(tmp_path):
    m, run, view, t = at_p5_gate(tmp_path)
    root = Path(view.values["project_root"])
    other = (root / "04-tests" / "test_req_001.py").read_text()
    before = ArtefactStore(root).load().tests
    m.resume(run, {"action": "change_item", "item": "test_req_002.py", "feedback": "Also test exactly 2 h"})
    view = to_gate(m, run, "P5")
    prompt = [c for c in t.calls if c["prompt"] == "test.cases"][-1]["messages"][1]["content"]
    assert "Also test exactly 2 h" in prompt and "REQ-002" in prompt
    after = ArtefactStore(root).load().tests
    old2 = {tid for tid, tc in before.items() if "REQ-002" in tc.verifies}
    assert old2 and not old2 & set(after), "the old TST elements of REQ-002 are replaced"
    assert {tid for tid, tc in after.items() if "REQ-001" in tc.verifies} == \
        {tid for tid, tc in before.items() if "REQ-001" in tc.verifies}, "REQ-001's tests keep their IDs"
    assert (root / "04-tests" / "test_req_001.py").read_text() == other
    item = next(i for i in view.gate["items"] if i["key"] == "test_req_002.py")
    assert item["note"] == "rewritten as asked: Also test exactly 2 h" and view.gate["counts"], "tests ran again"


@pytest.mark.req("ENV-41", "ENV-02")
def test_tests_that_did_not_run_can_never_be_approved(tmp_path):
    """Number Guess run: P5 let 29 tests be approved while pytest had aborted collection and 0 had run."""
    m, run, view, t = at_p5_gate(tmp_path)
    root = Path(view.values["project_root"])
    m.resume(run, {"action": "edit_item", "item": "test_req_002.py",
                   "fields": {"content": 'def test_x():\n    """ends in a quote "too high""""\n'}})
    view = to_gate(m, run, "P5")
    assert view.gate["blocked"] and "could not collect" in view.gate["blocked"]
    m.resume(run, {"action": "approve"})
    view = to_gate(m, run, "P5")
    assert all(i["status"] == "approved" for i in view.gate["items"]), "items can be approved …"
    assert view.values["phase"] == "P5", "… but the phase does not close while the tests did not run"
    assert any(e["kind"] == "check_failed" for e in m.events(run))


@pytest.mark.req("ENV-43", "ENV-44", "ENV-41")
def test_p5_shows_how_many_seeded_faults_the_tests_of_a_passing_requirement_catch(tmp_path):
    t = CodeAwareTransport({"requirements.clarify": [NO_QUESTIONS], "requirements.draft": [DRAFT], **ALL})
    llm = LLMClient(LLMConfig(api_key="x", mode="live", cache_path=tmp_path / "llm.sqlite"), t)
    m = RunManager(tmp_path / "home", llm, phases=("P1", "P2", "P4", "P5"), seeded_faults=4)
    run = m.start("Room booking", "Students book rooms.")
    approve_through(m, run, ("P1", "P2", "P4"))
    rows = {r["id"]: r for r in to_gate(m, run, "P5").gate["rows"]}
    s = rows["REQ-002"]["strength"]
    assert 1 <= s["total"] <= 4 and 0 <= s["caught"] <= s["total"] and len(s["faults"]) == s["total"]
    assert all("(OP-" in f["label"] for f in s["faults"]), "each fault names the operation it was seeded in"
    assert "strength" not in rows["REQ-001"], "a failing requirement is not checked: its tests are red already"
    msgs = [e["msg"] for e in m.events(run)]
    assert any(x.startswith("Test strength: ") and "seeded fault(s) caught" in x for x in msgs)


class DesignTestsTransport(CodeAwareTransport):
    """Also writes REQ-001's unit and scenario tests (tests.fakes_tests.design_answer)."""

    def complete(self, model, messages, temperature, json_mode, reasoning=None):
        import json
        from env.llm.transport import Completion
        from tests.fakes_tests import design_answer
        for prompt in ("test.unit", "test.scenario"):
            if f"[prompt:{prompt}]" in messages[0]["content"]:
                self.calls.append({"prompt": prompt, "messages": messages})
                return Completion(json.dumps(design_answer(prompt, messages[1]["content"])), 50, 10)
        return super().complete(model, messages, temperature, json_mode, reasoning)


@pytest.mark.req("ENV-40", "ENV-41", "ENV-02")
def test_unit_and_scenario_tests_join_their_requirements_module(tmp_path):
    t = DesignTestsTransport({"requirements.clarify": [NO_QUESTIONS], "requirements.draft": [DRAFT], **ALL})
    llm = LLMClient(LLMConfig(api_key="x", mode="live", cache_path=tmp_path / "llm.sqlite"), t)
    m = RunManager(tmp_path / "home", llm, phases=("P1", "P2", "P4", "P5"))
    run = m.start("Room booking", "Students book rooms.")
    approve_through(m, run, ("P1", "P2", "P4"))
    view = to_gate(m, run, "P5")
    g = view.gate
    assert [i["key"] for i in g["items"] if not i["key"].startswith("03-code/")] == [
        "test_req_001.py", "test_req_002.py", "conftest.py"], "UI unchanged"
    rows = {r["id"]: r for r in g["rows"]}
    req1 = {x["name"]: x["outcome"] for x in rows["REQ-001"]["tests"]}
    assert req1["cancel two days ahead"] == "passed" and req1["cancel one hour ahead is refused"] == "passed"
    assert req1["three hours are rejected"] == "passed" and req1["list is empty at first"] == "failed"
    assert g["tests"] == 2 + 4 + 2 and rows["REQ-001"]["status"] == "partial"
    assert rows["REQ-003"]["status"] == "untested"
    assert any("REQ-003: no test could be planned" in w for w in g["warnings"]), "untested is a warning"
    assert any(w.startswith("REQ-001: ") and "planned case(s) without a test" in w for w in g["warnings"])
    model = ArtefactStore(view.values["project_root"]).load()
    tests = {tc.name: tc for tc in model.tests.values()}
    assert (tests["cancel two days ahead"].level, tests["cancel two days ahead"].technique) == ("unit", "happy path")
    assert tests["cancel two days ahead"].verifies == ["REQ-001", "OP-001", "CLS-002"]
    assert tests["cancel one hour ahead is refused"].technique == "negative"
    assert tests["three hours are rejected"].level == "scenario" and "SEQ-001" in tests["three hours are rejected"].verifies
    links = {(tl.source, tl.target) for tl in model.traces if tl.type == "verifies"}
    assert all((tid, "REQ-001") in links for tid, tc in model.tests.items() if "REQ-001" in tc.verifies)
    src = (Path(view.values["project_root"]) / "04-tests" / "test_req_001.py").read_text()
    assert src.index("books_a_free_room") < src.index("cancel_two_days_ahead") < src.index("three_hours_are_rejected"), \
        "acceptance, then unit, then scenario tests in one module"
    msgs = [e["msg"] for e in m.events(run)]
    assert any(x.startswith("Test plan from requirements and design: 14 case(s) for 2 requirement(s)") for x in msgs)


# ---------------------------------------------------------------- repair until green (ADR 0026)
CODE_FIX = {"classification": "CODE_BUG", "explanation": "list_bookings is not implemented",
            "file": "app/booking_service.py", "fix": "Return the stored bookings"}
TEST_FIX = {"classification": "TEST_BUG", "explanation": "the test expects the wrong exception",
            "file": "app/booking_service.py", "fix": "Expect a ValueError for a 3 h booking"}


def _no_limit(list_body: str) -> dict:
    """A BookingService that accepts any duration (REQ-002 fails) with the given list_bookings body."""
    from tests.fakes_code import SERVICE
    return {**SERVICE, "methods": [
        {"name": "book", "body": "b = Booking(start=start, end=end, status=BookingStatus.ACTIVE, room=room)\n"
                                 "self._bookings = getattr(self, '_bookings', []) + [b]\nreturn b"},
        {"name": "list_bookings", "body": list_body}]}


def by_requirement(answers: dict):
    """failure.analyse answered per failing requirement: each analysis of a round names it in "What failed"."""
    def answer(messages):
        failure = messages[1]["content"].split("Where it happened")[0]
        r = next(a for rid, a in answers.items() if rid in failure)
        if isinstance(r, Exception):
            raise r
        return r
    return answer


def failing_p5(tmp_path, monkeypatch, analyse, broken=None, repaired=None, **script):
    """All phases (so the FailureAnalyst exists); P4 is approved with `broken` code (default: list_bookings is a
    stub); while P5 repairs, the CodeAgent writes `repaired` (default: the working service) for BookingService."""
    import tests.fakes_code as fc
    from tests.fakes_code import WORKING_SERVICE
    if broken:
        monkeypatch.setattr(fc, "SERVICE", broken)
    t = CodeAwareTransport({"requirements.clarify": [NO_QUESTIONS], "requirements.draft": [DRAFT],
                            "failure.analyse": [analyse], **ALL, **script})
    llm = LLMClient(LLMConfig(api_key="x", mode="live", cache_path=tmp_path / "llm.sqlite"), t)
    m = RunManager(tmp_path / "home", llm, deploy_mode="local")
    run = m.start("Room booking", "Students book rooms.")
    approve_through(m, run, ("P1", "P2"))
    to_gate(m, run, "P4")
    monkeypatch.setattr(fc, "SERVICE", repaired or WORKING_SERVICE)
    m.resume(run, {"action": "approve"})
    return m, run, to_gate(m, run, "P5"), t


@pytest.mark.req("ENV-42", "ENV-41", "NFR-06")
def test_failing_tests_are_repaired_automatically_before_the_p5_gate(tmp_path, monkeypatch):
    """Live run 2026-12-01: 7 of 17 generated tests failed and P5 only showed them. Now P5 repairs first."""
    m, run, view, t = failing_p5(tmp_path, monkeypatch, CODE_FIX)
    g = view.gate
    assert g["counts"] == {"passed": 2}, "the repaired code passes every generated test"
    rep = g["repair"]
    assert rep["rounds"] == 1 and rep["stopped"] is None
    [grp] = rep["entries"][0]["groups"]
    assert (grp["rid"], grp["classification"], grp["file"]) == ("REQ-001", "CODE_BUG", "app/booking_service.py")
    assert rep["entries"][0]["changed"] == ["03-code/app/booking_service.py"]
    analyse = next(c for c in t.calls if c["prompt"] == "failure.analyse")["messages"][1]["content"]
    assert "REQ-001" in analyse and "NotImplementedError" in analyse, "the analyst reads the failing test"
    item = next(i for i in g["items"] if i["key"] == "03-code/app/booking_service.py")
    assert item["status"] == "pending" and "repaired in P5" in item["note"], "code changed in P5 is reviewed"
    assert any(e["kind"] == "repair_round" for e in m.events(run))
    m.resume(run, {"action": "approve_item", "item": "03-code/app/booking_service.py"})
    view = to_gate(m, run, "P5")
    assert next(i for i in view.gate["items"] if i["key"] == "03-code/app/booking_service.py")["status"] == "approved"
    assert view.values["code_approvals"]["app/booking_service.py"], "approved like a P4 file"


@pytest.mark.req("ENV-42", "NFR-06")
def test_one_repair_round_fixes_code_and_tests_of_several_requirements(tmp_path, monkeypatch):
    import re as _re
    analyse = by_requirement({"REQ-001": CODE_FIX, "REQ-002": TEST_FIX})

    def fixed(messages):  # the TestAgent changes only the failing test it is shown (live run 2026-12-04)
        tid = _re.search(r'trace\("(TST-\d+)"\)', messages[1]["content"]).group(1)
        return {"imports": [], "tests": [{"id": tid, "body":
                "svc = BookingService()\nwith pytest.raises(Exception):\n    svc.book(Room(name='A', capacity=2), "
                "datetime(2026, 12, 1, 10), datetime(2026, 12, 1, 13))\nassert svc.list_bookings() == []"}]}
    m, run, view, t = failing_p5(tmp_path, monkeypatch, analyse, broken=_no_limit("raise NotImplementedError"),
                                 **{"test.fix": [fixed]})
    rep = view.gate["repair"]
    assert rep["rounds"] == 1 and view.gate["counts"] == {"passed": 2}, "one round, both requirements green"
    entry = rep["entries"][0]
    assert {g["rid"]: g["classification"] for g in entry["groups"]} == {"REQ-001": "CODE_BUG", "REQ-002": "TEST_BUG"}
    assert entry["changed"] == ["03-code/app/booking_service.py", "04-tests/test_req_002.py"]
    fix = [c for c in t.calls if c["prompt"] == "test.fix"][-1]["messages"][1]["content"]
    assert "REQ-002" in fix and "Expect a ValueError for a 3 h booking" in fix, "the analysis is the instruction"
    assert not [c for c in t.calls if c["prompt"] == "test.cases"][2:], "no module was rewritten"
    src = (Path(view.values["project_root"]) / "04-tests" / "test_req_002.py").read_text()
    assert "assert svc.list_bookings() == []" in src
    item = next(i for i in view.gate["items"] if i["key"] == "test_req_002.py")
    assert item["status"] == "pending" and "repaired in P5" in item["note"]


@pytest.mark.req("ENV-42", "NFR-06")
def test_p5_repair_stops_when_a_round_makes_no_progress_and_explains_why(tmp_path, monkeypatch):
    from tests.fakes_code import SERVICE
    m, run, view, t = failing_p5(tmp_path, monkeypatch, CODE_FIX, repaired=SERVICE)  # the "fix" is still broken
    rep = view.gate["repair"]
    assert rep["rounds"] == 1 and "no progress" in rep["stopped"]
    row = next(r for r in view.gate["rows"] if r["id"] == "REQ-001")
    assert row["status"] == "fail" and row["repair"], "the failing requirement says what was tried"
    assert row["repair"][-1]["explanation"] == "list_bookings is not implemented"
    assert "app/booking_service.py" in row["repair"][-1]["action"]
    assert len([c for c in t.calls if c["prompt"] == "failure.analyse"]) == 1
    stop = [e for e in m.events(run) if e["kind"] == "repair_round" and e.get("stopped")]
    assert stop and "no progress" in stop[-1]["msg"]


@pytest.mark.req("ENV-42", "NFR-06")
def test_p5_repair_rounds_are_capped(tmp_path, monkeypatch):
    import env.orchestrator.graph as graph
    monkeypatch.setattr(graph, "MAX_TEST_REPAIR_ROUNDS", 1)
    half = _no_limit("return list(getattr(self, '_bookings', []))")  # REQ-001 fixed, REQ-002 still fails
    m, run, view, _ = failing_p5(tmp_path, monkeypatch, CODE_FIX, broken=_no_limit("raise NotImplementedError"),
                                 repaired=half)
    rep = view.gate["repair"]
    assert rep["rounds"] == 1 and "1 automatic repair round" in rep["stopped"]
    assert {r["id"]: r["status"] for r in view.gate["rows"]}["REQ-001"] == "pass"


@pytest.mark.req("ENV-42", "ENV-60", "NFR-06")
def test_an_ambiguous_requirement_in_p5_becomes_a_ticket_and_is_not_retried(tmp_path, monkeypatch):
    unclear = dict(CODE_FIX, classification="SPEC_AMBIGUITY", explanation="REQ-001 does not say what a list shows")
    m, run, view, t = failing_p5(tmp_path, monkeypatch, unclear)
    rep = view.gate["repair"]
    assert rep["rounds"] == 1 and "developer" in rep["stopped"]
    assert rep["entries"][0]["changed"] == [] and rep["entries"][0]["tickets"] == ["CR-001"]
    c = ArtefactStore(view.values["project_root"]).load().changes["CR-001"]
    assert (c.kind, c.source, c.target) == ("requirement", "failure_analyst", "REQ-001")
    assert len([x for x in t.calls if x["prompt"] == "failure.analyse"]) == 1, "not analysed again"


@pytest.mark.req("ENV-42", "NFR-06", "ENV-05")
def test_an_exhausted_budget_stops_the_p5_repair_and_hands_back(tmp_path, monkeypatch):
    from env.llm.transport import BudgetExhausted
    analyse = by_requirement({"REQ-001": BudgetExhausted("daily token limit of 10 reached")})
    m, run, view, _ = failing_p5(tmp_path, monkeypatch, analyse)
    rep = view.gate["repair"]
    assert view.gate["gate"] == "P5" and "budget" in rep["stopped"], "the developer gets the tests, not a crash"
    assert {r["id"]: r["status"] for r in view.gate["rows"]}["REQ-001"] == "fail"


@pytest.mark.req("ENV-42", "NFR-06")
def test_a_p5_repair_round_that_makes_things_worse_is_undone(tmp_path, monkeypatch):
    """Live run 2026-12-02: repair rounds went 99 → 90 → 105 → 61 passing tests; every round was kept. Now a round
    that leaves more failures than before is undone: the file that hurt is put back on its own (salvage_repair),
    and the next round sees the same failures, so the series stops, saying why."""
    worse = _no_limit("raise NotImplementedError")  # REQ-001 still fails and REQ-002 now fails too
    m, run, view, t = failing_p5(tmp_path, monkeypatch, CODE_FIX, repaired=worse)
    g = view.gate
    assert g["repair"]["entries"][0]["reverted"] == ["03-code/app/booking_service.py"]
    assert "no progress" in g["repair"]["stopped"]
    assert g["counts"] == {"passed": 1, "failed": 1}, "back to the state before the round"
    src = (Path(view.values["project_root"]) / "03-code" / "app" / "booking_service.py").read_text()
    assert "timedelta(hours=2)" in src, "the code from before the round is back"
    assert next(i for i in g["items"] if i["key"] == "03-code/app/booking_service.py")["status"] == "approved", \
        "nothing left to review"


@pytest.mark.req("ENV-42", "NFR-06")
def test_a_round_keeps_the_files_that_help_and_reverts_the_ones_that_hurt(tmp_path):
    """Live run 2026-12-02 (5th): every round fixed some tests and broke others (40 → 56, 29 → 42); undoing the whole
    round threw the fixes away too, and the series stopped. Each changed code file — and the tests with the model as
    one unit — is reverted on its own; a revert is kept only if fewer tests fail."""
    from env.orchestrator.graph import salvage_repair, save_before_repair
    code, tests, model = tmp_path / "03-code" / "app", tmp_path / "04-tests", tmp_path / "model"
    for d in (code, tests, model):
        d.mkdir(parents=True)
    (code / "good.py").write_text("broken")
    (code / "bad.py").write_text("fine")
    (tests / "test_req_001.py").write_text("old")
    (model / "model.json").write_text("{}")
    save_before_repair(tmp_path)
    (code / "good.py").write_text("fixed")  # the round's fix: one failure less
    (code / "bad.py").write_text("broken")  # the round's damage: two failures more
    (code / "new.py").write_text("broken")  # a new file that breaks one more
    (tests / "test_req_001.py").write_text("new")  # rewritten tests (with the model): one failure less
    (model / "model.json").write_text('{"tests": 1}')

    def score():
        n = sum((code / f).read_text() == "broken" for f in ("good.py", "bad.py")) * 2
        n += (code / "new.py").exists() and 1
        return [0, n + ((tests / "test_req_001.py").read_text() == "old")]

    kept, reverted = salvage_repair(tmp_path, score)
    assert kept == [0, 0] and reverted == ["03-code/app/bad.py", "03-code/app/new.py"]
    assert (code / "good.py").read_text() == "fixed" and (code / "bad.py").read_text() == "fine"
    assert not (code / "new.py").exists(), "a file the round added is removed again"
    assert (tests / "test_req_001.py").read_text() == "new" and "tests" in (model / "model.json").read_text()


@pytest.mark.req("ENV-42", "NFR-06")
def test_a_fix_and_the_callers_it_needs_are_changed_in_the_same_round(tmp_path, monkeypatch):
    """Live run 2026-12-03 (expense tracker): ExpenseService.add_expense was fixed to return the Expense, but its
    caller ExpenseController.add was never changed with it — the fix broke the page, was undone, six rounds in a
    row. The analyst names the callers in "also"; they are changed in the same round and kept as one unit."""
    fix = {**CODE_FIX, "also": [{"file": "app/main.py", "fix": "Print what list_bookings returns"},
                                {"file": "app/ghost.py", "fix": "a file that does not exist is ignored"}]}
    m, run, view, t = failing_p5(tmp_path, monkeypatch, fix)
    entry = view.gate["repair"]["entries"][0]
    assert view.gate["counts"] == {"passed": 2}
    assert entry["changed"][:2] == ["03-code/app/booking_service.py", "03-code/app/main.py"]
    assert entry["together"] == [["03-code/app/booking_service.py", "03-code/app/main.py"]]
    [grp] = entry["groups"]
    assert [a["file"] for a in grp["also"]] == ["app/main.py"], "only files that exist"
    assert grp["action"] == "change 03-code/app/booking_service.py + 03-code/app/main.py"
    sent = " ".join(c["messages"][1]["content"] for c in t.calls if c["prompt"] != "failure.analyse")
    assert "goes together with the change of app/booking_service.py" in sent, "the caller's fix knows why"
    analyse = next(c for c in t.calls if c["prompt"] == "failure.analyse")["messages"][1]["content"]
    assert "Where the application calls these operations" in analyse


def _salvage_project(tmp_path, files):
    from env.orchestrator.graph import save_before_repair
    code, model = tmp_path / "03-code" / "app", tmp_path / "model"
    for d in (code, model, tmp_path / "04-tests"):
        d.mkdir(parents=True, exist_ok=True)
    (model / "model.json").write_text("{}")
    for f in files:
        (code / f).write_text("old")
    save_before_repair(tmp_path)
    for f in files:
        (code / f).write_text("new")
    return code


@pytest.mark.req("ENV-42", "NFR-06")
def test_files_changed_for_one_fix_can_be_put_back_together(tmp_path):
    """A fix and its callers: each half alone is worse than the pair, the pair is worse than before. File by file
    nothing is put back (every single revert looks worse) and the round stays worse; as one unit it goes back."""
    from env.orchestrator.graph import salvage_repair
    code = _salvage_project(tmp_path, ("service.py", "controller.py"))

    def score():  # before: 33; the pair: 35; service alone: 40; controller alone: 38
        s, c = ((code / f).read_text() == "new" for f in ("service.py", "controller.py"))
        return [0, 35 if s and c else 40 if s else 38 if c else 33]

    pair = ["03-code/app/controller.py", "03-code/app/service.py"]
    assert salvage_repair(tmp_path, score, None) == ([0, 35], []), "file by file: stuck at worse"
    kept, reverted = salvage_repair(tmp_path, score, [pair])
    assert kept == [0, 33] and reverted == ["03-code/app/controller.py + 03-code/app/service.py"]


@pytest.mark.req("ENV-42", "NFR-06")
def test_a_good_file_in_a_group_that_hurts_is_kept(tmp_path):
    """Live run 2026-12-03 (Claude): the fixes of one round were linked into one unit (controller + service +
    main.py); the unit made it worse (111 → 87 passing) and was put back whole — with main.py's correct fix of the
    missing `formatted_total`. Each file of the unit is tried on its own too; the best result is kept."""
    from env.orchestrator.graph import salvage_repair
    code = _salvage_project(tmp_path, ("service.py", "controller.py", "main.py"))

    def score():  # 15 before; main.py's fix: -2; the service/controller change: +26
        s, c, m = ((code / f).read_text() == "new" for f in ("service.py", "controller.py", "main.py"))
        return [0, 15 - 2 * m + 13 * s + 13 * c]

    group = ["03-code/app/controller.py", "03-code/app/main.py", "03-code/app/service.py"]
    kept, reverted = salvage_repair(tmp_path, score, [group])
    assert kept == [0, 13], "main.py's fix stays"
    assert (code / "main.py").read_text() == "new" and (code / "service.py").read_text() == "old"
    assert (code / "controller.py").read_text() == "old"


@pytest.mark.req("ENV-42", "ENV-22", "NFR-06")
def test_tests_that_need_two_contradicting_designs_go_back_to_the_design(tmp_path, monkeypatch):
    """Live run 2026-12-03: the class diagram said add_expense -> Expense, a sequence returned a PageView; no code
    could pass both sets of tests. Such a failure changes no code: it is a design ticket, and P5 stays red."""
    conflict = {"classification": "DESIGN_CONFLICT", "file": "app/booking_service.py", "fix": "",
                "explanation": "The class diagram says list_bookings returns the bookings, SEQ-001 returns a count"}
    m, run, view, t = failing_p5(tmp_path, monkeypatch, conflict)
    rep = view.gate["repair"]
    assert rep["entries"][0]["changed"] == [] and "developer" in rep["stopped"] and "CR-001" in rep["stopped"]
    assert rep["entries"][0]["design_tickets"] == ["CR-001"]
    c = ArtefactStore(view.values["project_root"]).load().changes["CR-001"]
    assert (c.kind, c.source, c.state) == ("design", "failure_analyst", "open")
    assert "approve" not in view.gate["options"] and "change_earlier" in view.gate["options"]
    assert "P2 first" in rep["entries"][0]["groups"][0]["action"]


@pytest.mark.req("ENV-42", "NFR-06")
def test_after_a_change_was_put_back_the_next_round_is_told_why(tmp_path, monkeypatch):
    """The same fix was made and undone six times in a row: "repair again" now says what was put back."""
    worse = _no_limit("raise NotImplementedError")  # the repair makes things worse: it is put back
    m, run, view, t = failing_p5(tmp_path, monkeypatch, CODE_FIX, repaired=worse)
    assert view.gate["repair"]["entries"][0]["reverted"] == ["03-code/app/booking_service.py"]
    first = len([c for c in t.calls if c["prompt"] == "failure.analyse"])
    m.resume(run, {"action": "repair"})
    view = to_gate(m, run, "P5")
    analyses = [c["messages"][1]["content"] for c in t.calls if c["prompt"] == "failure.analyse"]
    assert len(analyses) == first + 1
    assert "the change to 03-code/app/booking_service.py was undone because it made MORE tests fail" in analyses[-1]
    assert "was undone" not in analyses[0], "the first round had nothing to report"
    assert "Already tried for these failures and put back" in analyses[-1]
    assert "- app/booking_service.py: Return the stored bookings" in analyses[-1], "the fix not to propose again"
    rejected = Path(view.values["project_root"]) / ".env-run" / "rejected" / "03-code" / "app" / "booking_service.py"
    assert rejected.is_file(), "the code that was put back stays readable"
    broke = view.gate["repair"]["earlier"][0]["broke"]["03-code/app/booking_service.py"]
    assert broke and broke[0].startswith("TST-002"), "it says which passing test the undone fix broke"
    assert "these tests that passed before failed" in analyses[-1] and "TST-002" in analyses[-1]
    assert analyses[-1].index("Already tried") < analyses[-1].index("What failed"), "its own section, never cut off"
    assert ".py:" not in broke[0] and "DID NOT RAISE" in broke[0], "what was wrong, not file:line"


@pytest.mark.req("ENV-42", "NFR-06")
def test_after_a_file_was_put_back_its_fixes_run_one_at_a_time():
    """Live run 2026-12-03 (Claude): load_log's correct fix and a wrong build_page fix were merged into the same
    file; the file went back as a whole, round after round. After a put-back, one fix per file per round."""
    from env.orchestrator.graph import plan_fixes, repair_stop
    load = {"key": "test_req_008.py", "tests": ["T1", "T2", "T3"], "action": "change 03-code/app/service.py"}
    page = {"key": "test_req_007.py", "tests": ["T4"], "action": "change 03-code/app/service.py"}
    api = {"key": "test_req_012.py", "tests": ["T5"], "action": "change 03-code/app/main.py"}
    planned = [(page, {"app/service.py": "build_page: empty totals on error"}),
               (load, {"app/service.py": "load_log: keep the log", "app/controller.py": "catch DataFileError"}),
               (api, {"app/main.py": "add formatted_total"})]
    fixes, together, deferred = plan_fixes(planned, set())
    assert len(fixes["app/service.py"]) == 2 and deferred == 0, "nothing was put back: every fix runs"
    fixes, together, deferred = plan_fixes(planned, {"app/service.py"})
    assert fixes["app/service.py"] == ["load_log: keep the log"], "the group with the most failing tests first"
    assert fixes["app/main.py"] == ["add formatted_total"], "other files are not held back"
    assert together == [["03-code/app/service.py", "03-code/app/controller.py"]] and deferred == 1
    assert page["action"].startswith("next round:")
    groups = [{"key": k, "count": 1} for k in ("test_req_007.py", "test_req_008.py")]
    same = {"round": 1, "before": sorted([g["key"], 1] for g in groups), "groups": [], "deferred": 1}
    assert repair_stop(groups, [same], 4) is None, "a fix still waits: not 'no progress'"
    assert "no progress" in repair_stop(groups, [{**same, "deferred": 0}], 4)


@pytest.mark.req("ENV-42", "NFR-06")
def test_a_round_that_died_before_it_was_judged_is_rolled_back(tmp_path):
    """Live run 2026-12-03: the server stopped in the middle of a repair round; its half-done code stayed on disk,
    the next round took it as its "before", and the undo restored 41 failing tests instead of 14."""
    from env.orchestrator.graph import close_round, rollback_interrupted, save_before_repair
    code = _salvage_project(tmp_path, ("service.py",))  # snapshot "old", then the round wrote "new" …
    assert rollback_interrupted(tmp_path), "… and was never judged: rolled back"
    assert (code / "service.py").read_text() == "old"
    assert not rollback_interrupted(tmp_path), "only once"
    save_before_repair(tmp_path)
    (code / "service.py").write_text("judged")
    close_round(tmp_path)  # the round finished: what it kept stays
    assert not rollback_interrupted(tmp_path) and (code / "service.py").read_text() == "judged"


@pytest.mark.req("ENV-42", "ENV-05")
def test_the_developer_can_fix_any_code_file_at_the_p5_gate(tmp_path, monkeypatch):
    """Live run 2026-12-04 (Kaffeekasse): three repair series left 7 tests red; the bug was in kitty_repository.py,
    whose repair had been undone — so the file was not offered at P5 and the developer could not fix it there.
    Every code file is offered; a file nobody touched stays approved by its P4 hash, an edited one is reviewed."""
    import re as _re
    worse = _no_limit("raise NotImplementedError")
    m, run, view, _ = failing_p5(tmp_path, monkeypatch, CODE_FIX, repaired=worse)
    key = "03-code/app/booking_service.py"
    item = next(i for i in view.gate["items"] if i["key"] == key)
    assert item["status"] == "approved", "untouched since P4: nothing to review"
    src = (Path(view.values["project_root"]) / key).read_text()
    fixed = _re.sub(r"(def list_bookings\(self[^\n]*\n(?:\s+\"\"\"[^\n]*\n)?)\s+raise NotImplementedError[^\n]*",
                    r"\1        return getattr(self, '_bookings', [])", src)
    assert fixed != src
    m.resume(run, {"action": "edit_item", "item": key, "fields": {"content": fixed}})
    view = to_gate(m, run, "P5")
    assert view.gate["counts"] == {"passed": 2}, "the tests ran again on the developer's fix"
    item = next(i for i in view.gate["items"] if i["key"] == key)
    assert item["status"] == "pending", "an edited file is reviewed before P5 closes"
    assert "approve" in view.gate["options"]


@pytest.mark.req("ENV-41", "ENV-42")
def test_a_skipped_test_is_unresolved_like_a_failing_one(tmp_path):
    """Live run 2026-12-04 (Jass-Tisch): the TestAgent wrote `pytest.skip("table code not exposed on Player")` into 7
    tests. Skipped is neither passed nor failed, so P5 could have closed with 7 tests that test nothing."""
    m, run, view, _ = at_p5_gate(tmp_path)
    root = Path(view.values["project_root"]) / "04-tests"
    src = (root / "test_req_002.py").read_text()
    skipped = src.replace("def test_tst002_rejects_a_3_h_booking():",
                          "def test_tst002_rejects_a_3_h_booking():\n    pytest.skip('no way to reach the room')", 1)
    assert skipped != src and "import pytest" in skipped
    m.resume(run, {"action": "edit_item", "item": "test_req_002.py", "fields": {"content": skipped}})
    g = to_gate(m, run, "P5").gate
    assert g["counts"].get("skipped") == 1
    group = next(x for x in g["failures"] if "TST-002" in x["tests"])
    assert "skipped" in group["failure"] and "no way to reach the room" in group["failure"]
    assert "approve" not in g["options"] and "drop_test" in g["options"], "resolve it: fix the test or remove it"


@pytest.mark.req("ENV-42", "NFR-06")
def test_a_targeted_test_fix_is_kept_or_put_back_module_by_module(tmp_path):
    """Live run 2026-12-04: all test changes of a round were one unit with the model, so one bad test change took
    every good one with it. A targeted fix leaves the model alone: each changed module is judged on its own."""
    from env.orchestrator.graph import salvage_repair, save_before_repair
    tests, model = tmp_path / "04-tests", tmp_path / "model"
    (tmp_path / "03-code" / "app").mkdir(parents=True)
    for d in (tests, model):
        d.mkdir(parents=True)
    (tests / "test_req_001.py").write_text("wrong")
    (tests / "test_req_002.py").write_text("fine")
    (model / "model.json").write_text("{}")
    save_before_repair(tmp_path)
    (tests / "test_req_001.py").write_text("fixed")  # the good fix: one failure less
    (tests / "test_req_002.py").write_text("broken")  # the bad one: two failures more

    def score():
        return [0, ((tests / "test_req_001.py").read_text() == "wrong")
                + 2 * ((tests / "test_req_002.py").read_text() == "broken")]

    kept, reverted = salvage_repair(tmp_path, score)
    assert kept == [0, 0] and reverted == ["04-tests/test_req_002.py"]
    assert (tests / "test_req_001.py").read_text() == "fixed", "the good test fix stays"


@pytest.mark.req("ENV-42")
def test_repair_again_tells_the_analyst_what_the_last_series_decided(tmp_path, monkeypatch):
    """Live run 2026-12-04 (Jass-Tisch): the same four tests were a code bug, a test bug, a code bug, a design
    conflict and a code bug — each series judged from scratch. Now the earlier verdicts and what came of them are
    shown, and a verdict is changed only with a reason."""
    import re as _re

    def same(messages):  # a test fix that does not help: the test stays red
        tid = _re.search(r'trace\("(TST-\d+)"\)', messages[1]["content"]).group(1)
        return {"imports": [], "tests": [{"id": tid, "body": "assert BookingService().list_bookings() == [1]"}]}
    m, run, view, t = failing_p5(tmp_path, monkeypatch, TEST_FIX, repaired=_no_limit("raise NotImplementedError"),
                                 **{"test.fix": [same, same]})
    assert "no progress" in view.gate["repair"]["stopped"]
    m.resume(run, {"action": "repair"})
    to_gate(m, run, "P5")
    last = [c for c in t.calls if c["prompt"] == "failure.analyse"][-1]["messages"][1]["content"]
    assert "earlier round 1: TEST_BUG — the test expects the wrong exception" in last
    first = [c for c in t.calls if c["prompt"] == "failure.analyse"][0]["messages"][1]["content"]
    assert "(none: this is the first analysis)" in first
