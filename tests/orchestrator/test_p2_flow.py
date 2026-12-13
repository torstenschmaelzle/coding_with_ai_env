import pytest

from env.artefacts.store import ArtefactStore
from env.orchestrator.runner import RunManager
from tests.fakes import DRAFT, NO_QUESTIONS, scripted_llm
from tests.fakes_design import ALL
from tests.orchestrator.test_p1_flow import to_gate

SCRIPT = {"requirements.clarify": [NO_QUESTIONS], "requirements.draft": [DRAFT], **ALL}


def at_p2_gate(tmp_path, script=SCRIPT):
    llm, t = scripted_llm(tmp_path, script)
    m = RunManager(tmp_path / "home", llm, phases=("P1", "P2"))
    run = m.start("Room booking", "Students book rooms.")
    to_gate(m, run, "P1")
    m.resume(run, {"action": "approve"})
    return m, run, to_gate(m, run, "P2"), t


def approve_design(m, run, stop_at_p3=False):
    """Approve P2 view by view (ADR 0014): every gate shows the diagrams of one more view. P3 (ADR 0020) follows
    P2 when the run has a critic: approved too, unless `stop_at_p3` (the P3 tests look at it)."""
    seen = []
    m.wait(run)
    for _ in range(20):  # bounded: a diagram blocked by a finding or a conflict must fail the test, not hang it
        v = m.view(run)
        if v.status == "waiting" and v.gate["gate"] == "P3" and not stop_at_p3:
            m.resume(run, {"action": "approve"})
            m.wait(run)
            continue
        if v.status != "waiting" or v.gate["gate"] != "P2":
            return seen
        seen.append([i["key"] for i in v.gate["items"] if i["status"] != "approved"])
        m.resume(run, {"action": "approve"})
        m.wait(run)
    blocked = [(i["key"], i["status"], i.get("findings")) for i in m.view(run).gate["items"] if i["status"] != "approved"]
    raise AssertionError(f"P2 never completed; still open: {blocked}")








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
    from tests.fakes_design import FULL
    revised = copy.deepcopy(FULL)
    revised["classes"]["classes"][1]["attributes"].append({"name": "note", "type": "str"})
    m, run, view, t = at_p2_gate(tmp_path, {**SCRIPT, "design.all": [FULL, revised]})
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











