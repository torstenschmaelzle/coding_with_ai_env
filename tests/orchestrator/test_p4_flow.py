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
from tests.orchestrator.test_p2_flow import approve_through


def at_p4_gate(tmp_path):
    t = CodeAwareTransport({"requirements.clarify": [NO_QUESTIONS], "requirements.draft": [DRAFT], **ALL})
    llm = LLMClient(LLMConfig(api_key="x", mode="live", cache_path=tmp_path / "llm.sqlite"), t)
    m = RunManager(tmp_path / "home", llm, phases=("P1", "P2", "P4"))
    run = m.start("Room booking", "Students book rooms.")
    approve_through(m, run, ("P1", "P2"))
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
    assert any("Store bookings in SQLite" in c["messages"][1]["content"] for c in t.calls if c["prompt"] == "code.all")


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


@pytest.mark.req("ENV-02", "ENV-30")
def test_files_are_reviewed_one_by_one_in_reading_order(tmp_path):
    m, run, view, _ = at_p4_gate(tmp_path)
    items = view.gate["items"]
    groups = [i["group"] for i in items]
    assert groups == sorted(groups, key=["Enumerations", "Entities", "Services", "Entry point", "Dependencies",
                                         "Package"].index), "enums, entities, services, then the glue"
    assert [i["key"] for i in items if i["group"] == "Entities"] == ["app/booking.py", "app/room.py"]
    for i in items[:-1]:
        m.resume(run, {"action": "approve_item", "item": i["key"]})
        view = to_gate(m, run, "P4")
    assert sum(i["status"] == "approved" for i in view.gate["items"]) == len(items) - 1
    m.resume(run, {"action": "approve_item", "item": items[-1]["key"]})
    m.wait(run)
    assert m.view(run).values["phase"] == "P5", "the last file closes the phase"


@pytest.mark.req("ENV-02", "ENV-63")
def test_an_edited_file_needs_approval_again_and_is_checked_for_drift(tmp_path):
    m, run, view, _ = at_p4_gate(tmp_path)
    root = ArtefactStore(view.values["project_root"]).root / "03-code"
    m.resume(run, {"action": "approve_item", "item": "app/room.py"})
    to_gate(m, run, "P4")
    src = (root / "app" / "booking_service.py").read_text().replace("def list_bookings(self)", "def all_bookings(self)")
    m.resume(run, {"action": "edit_item", "item": "app/booking_service.py", "fields": {"content": src}})
    view = to_gate(m, run, "P4")
    assert "def all_bookings" in (root / "app" / "booking_service.py").read_text()
    item = next(i for i in view.gate["items"] if i["key"] == "app/booking_service.py")
    assert item["status"] == "pending" and item["note"] == "edited by the developer"
    assert any("all_bookings" in d for d in view.gate["drift_by_file"]["app/booking_service.py"]), "drift per file"
    assert next(i for i in view.gate["items"] if i["key"] == "app/room.py")["status"] == "approved"


@pytest.mark.req("ENV-31", "ENV-12")
def test_a_change_request_regenerates_only_that_class(tmp_path):
    m, run, view, t = at_p4_gate(tmp_path)
    root = ArtefactStore(view.values["project_root"]).root / "03-code"
    before = {p: (root / p).read_text() for p in ("app/booking.py", "app/room.py")}
    calls = len(t.calls)
    m.resume(run, {"action": "change_item", "item": "app/booking.py", "feedback": "cancel() must log the reason"})
    view = to_gate(m, run, "P4")
    new = t.calls[calls:]
    assert [c["prompt"] for c in new] [:1] == ["code.all"] and "cancel() must log the reason" in new[0]["messages"][1]["content"]
    assert (root / "app" / "room.py").read_text() == before["app/room.py"], "other files untouched"
    assert "# trace: OP-001" in (root / "app" / "booking.py").read_text(), "signatures come from the design"
