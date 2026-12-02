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
    m.resume(run, {"action": "approve"})
    m.wait(run)
    v = m.view(run)
    assert v.values["phase"] == "P6"
    model = ArtefactStore(v.values["project_root"]).load()
    assert {tc.status for tc in model.tests.values()} == {"approved"} and len(model.tests) == 2
    links = {(tl.source, tl.target, tl.type) for tl in model.traces}
    assert ("TST-002", "REQ-002", "verifies") in links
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
    assert any(c.outcome == "error" and "could not run" in c.message for c in broken.cases), "never shown as untested"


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


@pytest.mark.req("ENV-02", "ENV-40")
def test_test_modules_are_reviewed_one_per_requirement(tmp_path):
    m, run, view, _ = at_p5_gate(tmp_path)
    items = view.gate["items"]
    assert [(i["key"], i["requirement"]) for i in items] == [
        ("test_req_001.py", "REQ-001"), ("test_req_002.py", "REQ-002"), ("conftest.py", None)]
    for i in items:
        m.resume(run, {"action": "approve_item", "item": i["key"]})
        m.wait(run)
    assert m.view(run).values["phase"] == "P6", "the last module closes the phase"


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
    assert [i["key"] for i in g["items"]] == ["test_req_001.py", "test_req_002.py", "conftest.py"], "UI unchanged"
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
