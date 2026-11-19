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


def approve_design(m, run):
    """Approve P2 view by view (ADR 0014): every gate shows the diagrams of one more view."""
    seen = []
    m.wait(run)
    while (v := m.view(run)).status == "waiting" and v.gate["gate"] == "P2":
        seen.append([i["key"] for i in v.gate["items"] if i["status"] != "approved"])
        m.resume(run, {"action": "approve"})
        m.wait(run)
    return seen


@pytest.mark.req("ENV-02", "ENV-20")
def test_the_design_is_built_and_reviewed_view_by_view(tmp_path):
    m, run, view, t = at_p2_gate(tmp_path)
    assert [v["view"] for v in view.gate["views"]] == ["use_cases"], "one view at a time"
    assert [i["key"] for i in view.gate["items"]] == ["use_case"] and view.gate["items"][0]["group"] == "Scenarios"
    assert view.gate["upcoming"][0] == "Domain model"
    assert any("REQ-777" in w for w in view.gate["views"][0]["warnings"]), "warnings reach the developer"
    assert [c["prompt"] for c in t.calls if c["prompt"].startswith("design.")] == ["design.use_cases"]
    seen = approve_design(m, run)
    assert seen == [["use_case"], ["domain"], ["class"], ["sequence:SEQ-001"], ["state:SM-001"],
                    ["component", "deployment"]], "each view is reviewed before the next is built from it"
    done = m.view(run)
    assert done.status == "done" and done.values["phase"] == "P3"
    model = ArtefactStore(done.values["project_root"]).load()
    assert {c.status for c in model.classes.values()} == {"approved"}


@pytest.mark.req("ENV-03", "ENV-12")
def test_redesign_everything_starts_again_from_the_first_view(tmp_path):
    m, run, view, t = at_p2_gate(tmp_path)
    for _ in range(3):  # use cases, domain, classes approved
        m.resume(run, {"action": "approve"})
        view = to_gate(m, run, "P2")
    m.resume(run, {"action": "revise", "feedback": "Add a Staff-only RoomAdmin class"})
    view = to_gate(m, run, "P2")
    assert [v["view"] for v in view.gate["views"]] == ["use_cases"], "back to the first view"
    assert "Add a Staff-only RoomAdmin class" in t.calls[-1]["messages"][1]["content"]
    approve_design(m, run)
    model = ArtefactStore(m.view(run).values["project_root"]).load()
    assert len(model.classes) == 3, "the redesign replaced the draft instead of stacking a second copy"


@pytest.mark.req("ENV-05", "NFR-06")
def test_invalid_view_is_repaired_or_stops_at_an_error_gate(tmp_path):
    bad = {**CLASSES, "classes": [{**CLASSES["classes"][0], "description": "REQ-099"}]}
    llm, t = scripted_llm(tmp_path, {**SCRIPT, "design.classes": [bad]})
    m = RunManager(tmp_path / "home", llm, phases=("P1", "P2"))
    run = m.start("rb", "x")
    to_gate(m, run, "P1")
    m.resume(run, {"action": "approve"})
    for _ in range(2):  # use cases, domain
        to_gate(m, run, "P2")
        m.resume(run, {"action": "approve"})
    view = to_gate(m, run, "error")
    assert view.gate["phase"] == "P2" and "REQ-099" in view.gate["message"]
    assert [c["prompt"] for c in t.calls].count("design.classes") == 2, "one automatic repair first"
    m.resume(run, {"action": "reject"})
    m.wait(run)
    model = ArtefactStore(m.view(run).values["project_root"]).load()
    assert model.classes == {} and len(model.requirements) == 3, "P1 stays approved, the design draft is dropped"


def approve_through(m, run, gates):
    """Approve the given gates in order; P2 is approved view by view."""
    for gate in gates:
        if gate == "P2":
            to_gate(m, run, "P2")
            approve_design(m, run)
        else:
            to_gate(m, run, gate)
            m.resume(run, {"action": "approve"})


def _to_view(m, run, key):
    """Approve gate by gate until the diagram `key` is under review."""
    while True:
        view = to_gate(m, run, "P2")
        if any(i["key"] == key for i in view.gate["items"]):
            return view
        m.resume(run, {"action": "approve"})


@pytest.mark.req("ENV-22", "ENV-12", "ENV-06")
def test_asking_for_a_change_to_one_diagram_keeps_its_ids(tmp_path):
    import copy
    revised = copy.deepcopy(CLASSES)
    revised["classes"][1]["attributes"].append({"name": "note", "type": "str"})
    m, run, view, t = at_p2_gate(tmp_path, {**SCRIPT, "design.classes": [CLASSES, revised]})
    view = _to_view(m, run, "class")
    root = view.values["project_root"]
    before = ArtefactStore(root).load()
    booking = next(c for c in before.classes.values() if c.name == "Booking")
    m.resume(run, {"action": "change_item", "item": "class", "feedback": "Bookings get a note"})
    view = to_gate(m, run, "P2")
    request = t.calls[-1]["messages"][1]["content"]
    assert "Bookings get a note" in request and "@startuml" in request, "the agent sees the current diagram"
    after = ArtefactStore(root).load()
    assert set(after.classes) == set(before.classes), "no class got a new ID"
    assert [a.name for a in after.classes[booking.id].attributes][-1] == "note"
    item = next(i for i in view.gate["items"] if i["key"] == "class")
    assert item["status"] == "pending" and item["note"] == "changed as asked: Bookings get a note"


@pytest.mark.req("ENV-22", "ENV-21")
def test_editing_the_plantuml_source_goes_through_the_agent(tmp_path):
    m, run, view, t = at_p2_gate(tmp_path)
    m.resume(run, {"action": "edit_item", "item": "use_case", "fields": {"source": "@startuml\nactor Staff\n@enduml"}})
    view = to_gate(m, run, "P2")
    request = t.calls[-1]["messages"][1]["content"]
    assert "edited the PlantUML source" in request and "actor Staff" in request
    item = next(i for i in view.gate["items"] if i["key"] == "use_case")
    assert item["note"] == "re-checked: nothing needed to change", "the scripted agent kept the view as it was"
