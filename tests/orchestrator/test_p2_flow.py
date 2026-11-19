import pytest

from env.artefacts.store import ArtefactStore
from env.orchestrator.runner import RunManager
from tests.fakes import DRAFT, NO_QUESTIONS, scripted_llm
from tests.fakes_design import ALL, CLASSES
from tests.orchestrator.test_p1_flow import to_gate

SCRIPT = {"requirements.clarify": [NO_QUESTIONS], "requirements.draft": [DRAFT], **ALL}


def at_p2_gate(tmp_path, script=SCRIPT):
    llm, t = scripted_llm(tmp_path, script)
    m = RunManager(tmp_path / "home", llm, phases=("P1", "P2"))
    run = m.start("Room booking", "Students book rooms.")
    to_gate(m, run, "P1")
    m.resume(run, {"action": "approve"})
    return m, run, to_gate(m, run, "P2"), t


@pytest.mark.req("ENV-02", "ENV-20")
def test_p1_approval_leads_to_the_design_gate_with_all_views(tmp_path):
    m, run, view, t = at_p2_gate(tmp_path)
    assert [v["view"] for v in view.gate["views"]] == ["use_cases", "domain", "classes", "sequences", "states", "deployment"]
    assert any("REQ-777" in w for w in view.gate["views"][0]["warnings"]), "warnings reach the developer"
    model = ArtefactStore(view.values["project_root"]).load()
    assert model.classes["CLS-003"].status == "draft", "nothing is approved before the gate"
    m.resume(run, {"action": "approve"})
    m.wait(run)
    done = m.view(run)
    assert done.status == "done" and done.values["phase"] == "P3"
    model = ArtefactStore(done.values["project_root"]).load()
    assert {c.status for c in model.classes.values()} == {"approved"}


@pytest.mark.req("ENV-03", "ENV-12")
def test_revise_regenerates_from_the_last_approval_with_feedback(tmp_path):
    m, run, view, t = at_p2_gate(tmp_path)
    m.resume(run, {"action": "revise", "feedback": "Add a Staff-only RoomAdmin class"})
    view = to_gate(m, run, "P2")
    model = ArtefactStore(view.values["project_root"]).load()
    assert len(model.classes) == 3, "the revision replaced the draft instead of stacking a second copy"
    assert "Add a Staff-only RoomAdmin class" in t.calls[-1]["messages"][1]["content"]


@pytest.mark.req("ENV-05", "NFR-06")
def test_invalid_view_is_repaired_or_stops_at_an_error_gate(tmp_path):
    bad = {**CLASSES, "classes": [{**CLASSES["classes"][0], "description": "REQ-099"}]}
    m, run, view, t = None, None, None, None
    llm, t = scripted_llm(tmp_path, {**SCRIPT, "design.classes": [bad]})
    m = RunManager(tmp_path / "home", llm, phases=("P1", "P2"))
    run = m.start("rb", "x")
    to_gate(m, run, "P1")
    m.resume(run, {"action": "approve"})
    view = to_gate(m, run, "error")
    assert view.gate["phase"] == "P2" and "REQ-099" in view.gate["message"]
    assert [c["prompt"] for c in t.calls].count("design.classes") == 2, "one automatic repair first"
    m.resume(run, {"action": "reject"})
    m.wait(run)
    model = ArtefactStore(m.view(run).values["project_root"]).load()
    assert model.classes == {} and len(model.requirements) == 3, "P1 stays approved, the design draft is dropped"
