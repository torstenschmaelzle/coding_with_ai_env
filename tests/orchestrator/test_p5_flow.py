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
    prompts = [c["messages"][1]["content"] for c in t.calls if c["prompt"] == "test.all"]
    assert len(prompts) == 1, "every test in one call (ADR 0035)"
    for p in prompts:
        assert "raise NotImplementedError" in p, "it sees the interface rendered from the design"
        assert "timedelta(hours=2)" not in p and "a booking lasts at most 2 h" not in p, "never the bodies"


@pytest.mark.req("ENV-41", "ENV-02", "ENV-12")
def test_approval_commits_tests_and_revise_regenerates(tmp_path):
    m, run, view, t = at_p5_gate(tmp_path)
    m.resume(run, {"action": "revise", "feedback": "Also test an exactly 2 h booking"})
    view = to_gate(m, run, "P5")
    assert "Also test an exactly 2 h booking" in [c for c in t.calls if c["prompt"] == "test.all"][-1]["messages"][1]["content"]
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
    prompt = [c for c in t.calls if c["prompt"] == "test.all"][-1]["messages"][1]["content"]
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




# ---------------------------------------------------------------- repair until green (ADR 0026, ADR 0035)
SERVICE_PATH = "03-code/app/booking_service.py"


def _no_limit(list_body: str) -> dict:
    """A BookingService that accepts any duration (REQ-002 fails) with the given list_bookings body."""
    from tests.fakes_code import SERVICE
    return {**SERVICE, "methods": [
        {"name": "book", "body": "b = Booking(start=start, end=end, status=BookingStatus.ACTIVE, room=room)\n"
                                 "self._bookings = getattr(self, '_bookings', []) + [b]\nreturn b"},
        {"name": "list_bookings", "body": list_body}]}


def shown(messages, path: str) -> str:
    """A file as the repair prompt shows it (every file of the app and its tests, whole)."""
    import re as _re
    part = messages[1]["content"].split("All files of the app and its tests:", 1)[1].split("\nEarlier repair rounds", 1)[0]
    blocks = _re.split(r"^--- (\S+) ---$", part, flags=_re.M)
    return next(blocks[k + 1].strip("\n") + "\n" for k in range(1, len(blocks) - 1, 2) if blocks[k] == path)


def writes(service: dict, summary: str = "list_bookings is not implemented", **extra):
    """The RepairAgent's one-shot answer: BookingService with the bodies of `service`, written into the current file."""
    from tests.fakes_code import _fill

    def answer(messages):
        return {"summary": summary, "set_aside": [], "remaining": [], **extra, "files": [
            {"path": SERVICE_PATH, "content": _fill(shown(messages, SERVICE_PATH), {**service, "imports": []}),
             "why": summary}]}
    return answer


def failing_p5(tmp_path, monkeypatch, repaired=None, broken=None, **script):
    """P4 approved with `broken` code (default: list_bookings is a stub); each repair round writes `repaired`
    (default: the working service) into BookingService."""
    import tests.fakes_code as fc
    from tests.fakes_code import WORKING_SERVICE
    if broken:
        monkeypatch.setattr(fc, "SERVICE", broken)
    t = CodeAwareTransport({"requirements.clarify": [NO_QUESTIONS], "requirements.draft": [DRAFT],
                            "repair.oneshot": [writes(repaired or WORKING_SERVICE)], **ALL, **script})
    llm = LLMClient(LLMConfig(api_key="x", mode="live", cache_path=tmp_path / "llm.sqlite"), t)
    m = RunManager(tmp_path / "home", llm, deploy_mode="local")
    run = m.start("Room booking", "Students book rooms.")
    approve_through(m, run, ("P1", "P2"))
    to_gate(m, run, "P4")
    m.resume(run, {"action": "approve"})
    return m, run, to_gate(m, run, "P5"), t


@pytest.mark.req("ENV-42", "ENV-41", "NFR-06")
def test_failing_tests_are_repaired_in_one_call_before_the_p5_gate(tmp_path, monkeypatch):
    """Live run 2026-12-01: 7 of 17 generated tests failed and P5 only showed them. Now P5 repairs first, in ONE
    call that sees every failure and every file (ADR 0035)."""
    m, run, view, t = failing_p5(tmp_path, monkeypatch)
    g = view.gate
    assert g["counts"] == {"passed": 2}, "the repaired code passes every generated test"
    rep = g["repair"]
    assert rep["rounds"] == 1 and rep["stopped"] is None and rep["max"] == 3
    assert rep["entries"][0]["changed"] == [SERVICE_PATH]
    [call] = [c for c in t.calls if c["prompt"] == "repair.oneshot"]
    assert "NotImplementedError" in call["messages"][1]["content"], "the failure is in the one call"
    item = next(i for i in g["items"] if i["key"] == SERVICE_PATH)
    assert item["status"] == "pending" and "repaired in P5" in item["note"], "code changed in P5 is reviewed"


@pytest.mark.req("ENV-42", "NFR-06")
def test_a_round_without_progress_is_followed_by_the_next_until_the_cap(tmp_path, monkeypatch):
    """2026-12-11: one rule for every repair loop — up to three rounds, each with the earlier ones in view; a round
    that fixed nothing no longer ends the series (it had cut off fixes a further round with the reasons found)."""
    from tests.fakes_code import SERVICE
    m, run, view, t = failing_p5(tmp_path, monkeypatch, repaired=SERVICE)  # the "fix" changes nothing
    rep = view.gate["repair"]
    assert rep["rounds"] == 3 and "3 automatic repair round(s) used" in rep["stopped"]
    calls = [c for c in t.calls if c["prompt"] == "repair.oneshot"]
    assert len(calls) == 3
    assert "Round 1" in calls[1]["messages"][1]["content"], "a later round sees what the earlier one did"


@pytest.mark.req("ENV-42", "NFR-06")
def test_a_p5_round_that_makes_it_worse_is_undone(tmp_path, monkeypatch):
    worse = _no_limit("raise NotImplementedError")  # the "fix" drops the 2 h rule: one more test fails
    m, run, view, _ = failing_p5(tmp_path, monkeypatch, repaired=worse)
    rep = view.gate["repair"]
    # undone and noted, and the loop goes on to the cap (one rule for every loop, 2026-12-12)
    assert "made it worse" in rep["entries"][0]["note"] and view.gate["counts"].get("failed") == 1
    assert rep["rounds"] == rep["max"] and "cap" in rep["stopped"]
    src = (Path(view.values["project_root"]) / SERVICE_PATH).read_text()
    assert "a booking lasts at most 2 h" in src, "the round's changes were undone"


@pytest.mark.req("ENV-42", "ENV-62", "NFR-06")
def test_a_fix_that_needs_a_design_change_is_not_written_and_its_design_ticket_stays(tmp_path, monkeypatch):
    """Club lending run 15: the repair needed a method the class diagram lacks; half of its fix was written, broke
    a passing test, the round was undone — and the undo also deleted the design ticket, so every series repeated it.
    Now the fix waits for the design: no code written, the ticket kept, the automatic repair stops."""
    from tests.fakes_code import WORKING_SERVICE
    beyond = {**WORKING_SERVICE, "methods": [*WORKING_SERVICE["methods"], {"name": "export_all", "body": "return []"}]}
    m, run, view, _ = failing_p5(tmp_path, monkeypatch, repaired=beyond)
    rep = view.gate["repair"]
    assert "needs a design change first" in rep["stopped"]
    root = Path(view.values["project_root"])
    src = (root / SERVICE_PATH).read_text()
    assert "export_all" not in src and "raise NotImplementedError" in src, "none of the fix was written"
    model = ArtefactStore(root).load()
    [cid] = rep["entries"][0]["design_tickets"]
    assert model.changes[cid].kind == "design" and "export_all" in model.changes[cid].text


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
    m, run, view, _ = failing_p5(tmp_path, monkeypatch, repaired=worse)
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






@pytest.mark.req("ENV-43", "ENV-44", "ENV-41")
def test_p5_shows_how_many_seeded_faults_the_tests_of_a_passing_requirement_catch(tmp_path):
    """Re-enabled after the one-pipeline rewrite dropped it: green tests alone proved nothing (Number Guess run)."""
    t = CodeAwareTransport({"requirements.clarify": [NO_QUESTIONS], "requirements.draft": [DRAFT], **ALL})
    llm = LLMClient(LLMConfig(api_key="x", mode="live", cache_path=tmp_path / "llm.sqlite"), t)
    m = RunManager(tmp_path / "home", llm, phases=("P1", "P2", "P4", "P5"), seeded_faults=4)
    run = m.start("Room booking", "Students book rooms.")
    approve_through(m, run, ("P1", "P2", "P4"))
    rows = {r["id"]: r for r in to_gate(m, run, "P5").gate["rows"]}
    checked = [r for r in rows.values() if "strength" in r]
    assert checked, "every passing requirement is checked"
    for r in checked:
        s = r["strength"]
        assert r["status"] == "pass" and 0 <= s["caught"] <= s["total"] <= 4 and len(s["faults"]) == s["total"]
        assert all("(OP-" in f["label"] for f in s["faults"]), "each fault names the operation it was seeded in"
    assert all("strength" not in r for r in rows.values() if r["status"] != "pass"), "a red requirement is not checked"
    assert any(e["msg"].startswith("Test strength: ") for e in m.events(run))


@pytest.mark.req("ENV-42", "NFR-06")
def test_a_round_whose_call_failed_or_made_it_worse_does_not_end_the_loop():
    """Tic-tac-toe 2026-12-12: the provider did not answer for 15 minutes and the repair ended with rounds unused;
    the departure board ended after one worse round. Both cost their round; only the cap or the budget stops."""
    from env.orchestrator.graph import repair_stop
    left = [{"key": "04-tests/test_req_001.py", "count": 1}]
    noted = [{"round": 1, "groups": [], "note": "the repair call failed: ReadTimeout"}]
    assert repair_stop(left, noted, 3) is None
    worse = [*noted, {"round": 2, "groups": [], "note": "round 2 made it worse (1 → 3 failing tests)"}]
    assert repair_stop(left, worse, 3) is None
    assert "cap" in repair_stop(left, [*worse, {"round": 3, "groups": []}], 3)
    assert "budget" in repair_stop(left, [{"round": 1, "groups": [], "stopped": "the LLM budget is exhausted"}], 3)
