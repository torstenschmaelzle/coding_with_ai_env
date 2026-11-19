import subprocess

import pytest

from env.artefacts.store import ArtefactStore
from env.llm.client import LLMClient
from env.llm.config import LLMConfig
from env.orchestrator.runner import RunManager
from tests.fakes import DRAFT, NO_QUESTIONS
from tests.fakes_code import CodeAwareTransport
from tests.fakes_design import ALL
from tests.orchestrator.test_p1_flow import to_gate


def at_p4_gate(tmp_path):
    t = CodeAwareTransport({"requirements.clarify": [NO_QUESTIONS], "requirements.draft": [DRAFT], **ALL})
    llm = LLMClient(LLMConfig(api_key="x", mode="live", cache_path=tmp_path / "llm.sqlite"), t)
    m = RunManager(tmp_path / "home", llm, phases=("P1", "P2", "P4"))
    run = m.start("Room booking", "Students book rooms.")
    for gate in ("P1", "P2"):
        to_gate(m, run, gate)
        m.resume(run, {"action": "approve"})
    return m, run, to_gate(m, run, "P4"), t


@pytest.mark.req("ENV-30", "ENV-31", "ENV-02")
def test_design_approval_leads_to_checked_code_at_the_p4_gate(tmp_path):
    m, run, view, _ = at_p4_gate(tmp_path)
    g = view.gate
    assert "app/booking_service.py" in g["files"] and "app/main.py" in g["files"] and "requirements.txt" in g["files"]
    assert g["check_ok"] and g["drift"] == [], "generated code imports and matches the design exactly"
    assert g["stubs"] == ["BookingService.list_bookings"], "the broken body is visible as a stub"
    assert g["entry"]["run"] == "python -m app.main"
    root = view.values["project_root"]
    m.resume(run, {"action": "approve"})
    m.wait(run)
    assert m.view(run).values["phase"] == "P5"
    log = subprocess.run(["git", "-C", root, "log", "--format=%s"], capture_output=True, text=True).stdout
    assert log.splitlines()[0].startswith("P4: approve")
    tracked = subprocess.run(["git", "-C", root, "ls-files", "03-code"], capture_output=True, text=True).stdout
    assert "03-code/app/booking.py" in tracked


@pytest.mark.req("ENV-12")
def test_revise_regenerates_the_code_from_the_approved_design(tmp_path):
    m, run, view, t = at_p4_gate(tmp_path)
    root = view.values["project_root"]
    (ArtefactStore(root).root / "03-code" / "app" / "leftover.py").write_text("x = 1\n")
    m.resume(run, {"action": "revise", "feedback": "Store bookings in SQLite"})
    view = to_gate(m, run, "P4")
    assert "app/leftover.py" not in view.gate["files"]
    assert not (ArtefactStore(root).root / "03-code" / "app" / "leftover.py").exists(), "uncommitted attempt discarded"
    assert any("Store bookings in SQLite" in c["messages"][1]["content"] for c in t.calls if c["prompt"] == "code.class")


@pytest.mark.req("ENV-02", "ENV-12")
def test_reject_at_the_code_gate_leaves_no_generated_files(tmp_path):
    """Review 2026-11-19: reject only reset the model; the unapproved code stayed in 03-code/ although the
    activity feed said "nothing was written"."""
    m, run, view, _ = at_p4_gate(tmp_path)
    code = ArtefactStore(view.values["project_root"]).root / "03-code"
    assert (code / "app" / "booking.py").exists()
    m.resume(run, {"action": "reject"})
    m.wait(run)
    assert m.view(run).values["outcome"] == "rejected"
    assert not code.exists() or not any(code.rglob("*.py")), "nothing unapproved is left behind"
