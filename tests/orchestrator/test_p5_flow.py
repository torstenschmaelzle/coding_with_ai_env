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


def at_p5_gate(tmp_path):
    t = CodeAwareTransport({"requirements.clarify": [NO_QUESTIONS], "requirements.draft": [DRAFT], **ALL})
    llm = LLMClient(LLMConfig(api_key="x", mode="live", cache_path=tmp_path / "llm.sqlite"), t)
    m = RunManager(tmp_path / "home", llm)
    run = m.start("Room booking", "Students book rooms.")
    for gate in ("P1", "P2", "P4"):
        to_gate(m, run, gate)
        m.resume(run, {"action": "approve"})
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
    assert "import 'import os' not allowed" in w and "unknown/duplicate planned case 7" in w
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
