"""ADR 0030: in every phase the developer asks for a change in their own words; the ChangeAnalyst decides where it
starts, the run goes back to that phase, and the existing paths (change set, design change, code change) make it."""

from pathlib import Path

import pytest

from env.artefacts.store import ArtefactStore
from tests.orchestrator.test_change_request import at
from tests.orchestrator.test_p1_flow import to_gate
from tests.orchestrator.test_tickets import GROUPS_3H, deployed

ASK = "Groups of students should be able to book a room together"


def analysis(level, target=None):
    return {"level": level, "target": target, "reason": f"it is a {level} change"}


def ask(m, run, text=ASK):
    m.resume(run, {"action": "change_earlier", "fields": {"target": ""}, "feedback": text})


@pytest.mark.req("ENV-60", "ENV-61", "ENV-62", "C2")
def test_a_new_requirement_asked_for_in_p4_goes_back_to_p1_as_a_change_set(tmp_path):
    m, run, t = at(tmp_path, ("P1", "P2"), phases=("P1", "P2", "P4"),
                   **{"change.analyse": [analysis("requirements")], "requirements.assess": [GROUPS_3H]})
    view = to_gate(m, run, "P4")
    assert "change_earlier" in view.gate["options"]
    ask(m, run)
    view = to_gate(m, run, "P1")
    model = ArtefactStore(view.values["project_root"]).load()
    [cid] = list(model.changes)
    assert model.changes[cid].kind == "requirement" and model.changes[cid].text == ASK
    assert any(r.name == "Groups book rooms together" for r in model.requirements.values()), "the new requirement"
    analyse = next(c for c in t.calls if c["prompt"] == "change.analyse")["messages"][1]["content"]
    assert ASK in analyse and "REQ-001" in analyse and "app/" in analyse, "it sees requirements and code"
    msgs = [e["msg"] for e in m.events(run)]
    assert any(x.startswith("The change starts at the requirements") for x in msgs)


@pytest.mark.req("ENV-60", "ENV-62", "C2")
def test_a_design_change_on_one_diagram_goes_back_to_p2(tmp_path):
    import copy
    from tests.fakes_design import CLASSES
    revised = copy.deepcopy(CLASSES)
    revised["classes"][0]["attributes"].append({"name": "floor", "type": "int"})
    m, run, _ = at(tmp_path, ("P1", "P2"), phases=("P1", "P2", "P4"),
                   **{"change.analyse": [analysis("design", "class")], "design.classes": [CLASSES, revised]})
    to_gate(m, run, "P4")
    ask(m, run, "Rooms have a floor")
    view = to_gate(m, run, "P2")
    item = next(i for i in view.gate["items"] if i["key"] == "class")
    assert item["status"] == "pending" and "Rooms have a floor" in item["note"]
    assert ArtefactStore(view.values["project_root"]).load().changes["CR-001"].kind == "design"


@pytest.mark.req("ENV-60", "ENV-62", "C2")
def test_a_code_change_changes_its_file_and_is_reviewed_in_p4(tmp_path):
    m, run, _ = at(tmp_path, ("P1", "P2"), phases=("P1", "P2", "P4", "P5"),
                   **{"change.analyse": [analysis("code", "app/booking_service.py")]})
    view = to_gate(m, run, "P4")
    m.resume(run, {"action": "approve"})
    to_gate(m, run, "P5")
    ask(m, run, "list_bookings should return the newest booking first")
    view = to_gate(m, run, "P4")
    item = next(i for i in view.gate["items"] if i["key"] == "app/booking_service.py")
    assert item["status"] == "pending" and "CR-001" in item["note"]
    assert ArtefactStore(view.values["project_root"]).load().changes["CR-001"].kind == "code"


@pytest.mark.req("ENV-60", "ENV-62")
def test_p3_can_ask_for_a_change_too(tmp_path):
    from tests.orchestrator.test_p3_flow import NONE, at_p3
    m, run, _, view = at_p3(tmp_path, {"design.critique": [NONE], "change.analyse": [analysis("requirements")],
                                       "requirements.assess": [GROUPS_3H]})
    assert "change_earlier" in view.gate["options"]
    ask(m, run)
    view = to_gate(m, run, "P1")
    assert ArtefactStore(view.values["project_root"]).load().changes["CR-001"].kind == "requirement"


@pytest.mark.req("ENV-60", "ENV-61")
def test_a_p7_ticket_without_a_kind_is_classified(tmp_path):
    m, run, view, _ = deployed(tmp_path, **{"change.analyse": [analysis("bug", "app/booking_service.py")]})
    m.resume(run, {"action": "open_ticket", "fields": {"kind": "auto"}, "feedback": "Bookings of 2 h 20 min pass"})
    view = to_gate(m, run, "P7")
    [t] = view.gate["tickets"]
    assert t["kind"] == "bug"


@pytest.mark.req("C3")
def test_every_gate_offers_ask_for_a_change_with_the_system_deciding(tmp_path):
    from fastapi.testclient import TestClient
    from env.ui.app import create_app
    m, run, _ = at(tmp_path, ("P1", "P2"), phases=("P1", "P2", "P4"))
    to_gate(m, run, "P4")
    panel = TestClient(create_app(m)).get(f"/runs/{run}/panel").text
    assert "Ask for a change" in panel and "Let the system decide (recommended)" in panel


@pytest.mark.req("ENV-12", "ENV-60")
def test_a_new_requirement_asked_for_in_p1_is_added_to_the_draft(tmp_path):
    m, run, _ = at(tmp_path, (), phases=("P1", "P2"),
                   **{"change.analyse": [analysis("requirements")], "requirements.assess": [GROUPS_3H]})
    view = to_gate(m, run, "P1")
    assert "change_earlier" in view.gate["options"]
    ask(m, run)
    view = to_gate(m, run, "P1")
    names = {i["title"] for i in view.gate["items"]}
    assert "Groups book rooms together" in names, "added to the requirements under review"


@pytest.mark.req("ENV-60", "NFR-06")
def test_a_change_set_with_new_criteria_on_two_requirements_applies(tmp_path):
    """Live run 2026-12-05: two modified requirements with new criteria both used the handle $ac_3 and the run
    stopped ("handle $ac_3 is defined twice")."""
    from env.agents.requirements import ChangeSet, change_set_patch
    m, run, _ = at(tmp_path, ("P1",), phases=("P1", "P2"))
    view = to_gate(m, run, "P2")
    store = ArtefactStore(view.values["project_root"])
    model = store.load()
    crit = [{"ref": None, "given": "g", "when": "w", "then": f"t{i}"} for i in range(4)]
    req = {"name": "x", "description": "", "kind": "functional", "priority": "must", "nfr_category": None,
           "flags": [], "acceptance": crit}
    cs = ChangeSet.model_validate({"changes": [
        {"action": "modify", "ref": "REQ-001", "reason": "a", "requirement": {**req, "name": "Book a room"}},
        {"action": "modify", "ref": "REQ-002", "reason": "b", "requirement": {**req, "name": "Limit"}}],
        "questions": [], "fundamental": False, "reason": ""})
    patch, _, _ = change_set_patch(model, cs, "CR-009")
    store.apply(patch)
    after = store.load()
    assert len(after.requirements["REQ-001"].acceptance) == len(after.requirements["REQ-002"].acceptance) == 4


@pytest.mark.req("ENV-12", "ENV-60")
def test_a_revision_that_drops_a_criterion_detaches_its_tests(tmp_path):
    """Live runs 2026-12-03 / 2026-12-05: "TST-137 refers to AC-022, which does not exist" refused the revision."""
    from env.agents.requirements import RevisedRequirement, requirement_patch
    m, run, view, _ = deployed(tmp_path)
    store = ArtefactStore(view.values["project_root"])
    model = store.load()
    tid, t = next((k, v) for k, v in model.tests.items() if "AC-002" in v.verifies)
    rev = RevisedRequirement(name="Booking lasts at most 3 h", kind="functional",
                             acceptance=[{"ref": None, "given": "a free room", "when": "a student books 4 h",
                                          "then": "the booking is rejected"}])
    patch, _ = requirement_patch(model, "REQ-002", rev, "drop AC-002")
    store.apply(patch)  # raised PatchError before
    after = store.load()
    assert "AC-002" not in after.tests[tid].verifies and after.tests[tid].oracle_ref != "AC-002"
    assert "REQ-002" in after.tests[tid].verifies, "still a test of its requirement"
