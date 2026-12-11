"""ADR 0014 / P7 path: a change to an earlier phase reaches exactly what depends on it."""

from pathlib import Path

import pytest

from env.artefacts.store import ArtefactStore
from env.llm.client import LLMClient
from env.llm.config import LLMConfig
from env.orchestrator.runner import RunManager
from tests.fakes import DRAFT, NO_QUESTIONS
from tests.fakes_code import CodeAwareTransport
from tests.fakes_design import ALL
from tests.orchestrator.test_p1_flow import to_gate
from tests.orchestrator.test_p1_review import REVISED_R2
from tests.orchestrator.test_p2_flow import approve_design, approve_through


def at(tmp_path, gates, phases=("P1", "P2", "P4", "P5"), **script):
    t = CodeAwareTransport({"requirements.clarify": [NO_QUESTIONS], "requirements.draft": [DRAFT],
                            "requirements.revise": [REVISED_R2], "requirements.check": [{"conflicts": []}], **ALL,
                            **script})
    llm = LLMClient(LLMConfig(api_key="x", mode="live", cache_path=tmp_path / "llm.sqlite"), t)
    m = RunManager(tmp_path / "home", llm, phases=phases)
    run = m.start("Room booking", "Students book rooms.")
    approve_through(m, run, gates)
    return m, run, t


@pytest.mark.req("ENV-60", "ENV-61", "ENV-62", "C2")
def test_a_requirement_change_from_the_test_gate_goes_back_and_forward_again(tmp_path):
    m, run, t = at(tmp_path, ("P1", "P2", "P4"))
    to_gate(m, run, "P5")
    m.resume(run, {"action": "approve_item", "item": "test_req_001.py"})
    view = to_gate(m, run, "P5")
    root = Path(view.values["project_root"])
    assert {e["key"] for e in view.gate["earlier"]} >= {"REQ-002", "class", "sequence:SEQ-001"}
    code_before = {p: (root / "03-code" / p).read_text() for p in ("app/room.py", "app/booking.py")}
    calls_before = len(t.calls)
    m.resume(run, {"action": "change_earlier", "fields": {"target": "REQ-002"}, "feedback": "The limit is 3 h"})

    view = to_gate(m, run, "P1")
    model = ArtefactStore(root).load()
    assert model.requirements["REQ-002"].name == "Booking lasts at most 3 h"
    assert {i["key"]: i["status"] for i in view.gate["items"]}["REQ-002"] == "pending"
    assert model.requirements["REQ-001"].status == "approved", "the other requirements keep their approval"
    suspects = {eid for c in (model.use_cases, model.classes) for eid, el in c.items() if el.status == "suspect"}
    assert suspects, "what realises REQ-002 is suspect"
    assert all(el.status == "approved" for eid, el in model.classes.items() if eid not in suspects)

    m.resume(run, {"action": "approve_item", "item": "REQ-002"})
    view = to_gate(m, run, "P2")
    rechecked = [i for i in view.gate["items"] if i["note"].startswith("re-checked")]
    assert rechecked and all("still fits" in i["note"] for i in rechecked), "the agent re-checked each suspect"
    asked_again = {c["prompt"].split(".")[1] for c in t.calls[calls_before:] if c["prompt"].startswith("design.")}
    assert asked_again == {"all"}, "the suspect views are re-checked in ONE call over the whole design (ADR 0035)"
    approve_design(m, run)

    view = to_gate(m, run, "P4")
    assert {p: (root / "03-code" / p).read_text() for p in code_before} == code_before, \
        "the design still fits, so the code is not regenerated"
    m.resume(run, {"action": "approve"})
    view = to_gate(m, run, "P5")
    item = next(i for i in view.gate["items"] if i["key"] == "test_req_002.py")
    assert item["note"].startswith("rewritten:"), "the tests of the changed requirement were rewritten"
    assert next(i for i in view.gate["items"] if i["key"] == "test_req_001.py")["status"] == "approved"


@pytest.mark.req("ENV-60", "ENV-62", "C2")
def test_a_design_change_from_the_code_gate_regenerates_only_affected_files(tmp_path):
    import copy
    from tests.fakes_design import FULL
    revised = copy.deepcopy(FULL)
    revised["classes"]["classes"][0]["attributes"].append({"name": "floor", "type": "int"})  # Room gets a floor
    m, run, t = at(tmp_path, ("P1", "P2"), phases=("P1", "P2", "P4"), **{"design.all": [FULL, revised]})
    view = to_gate(m, run, "P4")
    root = Path(view.values["project_root"]) / "03-code"
    for i in view.gate["items"][:-1]:  # everything approved except the last file
        m.resume(run, {"action": "approve_item", "item": i["key"]})
        view = to_gate(m, run, "P4")
    service = (root / "app" / "booking_service.py").read_text()
    m.resume(run, {"action": "change_earlier", "fields": {"target": "class"}, "feedback": "Rooms have a floor"})

    view = to_gate(m, run, "P2")
    item = next(i for i in view.gate["items"] if i["key"] == "class")
    assert item["status"] == "pending" and item["note"] == "change request: Rooms have a floor"
    approve_design(m, run)
    view = to_gate(m, run, "P4")
    assert "floor" in (root / "app" / "room.py").read_text(), "the changed class is regenerated"
    assert (root / "app" / "booking_service.py").read_text() == service, "unaffected files are untouched"
    by = {i["key"]: i for i in view.gate["items"]}
    assert by["app/room.py"]["status"] == "pending" and by["app/room.py"]["note"].startswith("regenerated")
    # ADR 0016: the impact is transitive — Booking has a room: Room, BookingService works on Booking — so those
    # are reviewed again; the status enum depends on nothing that changed and keeps its approval
    assert by["app/booking_service.py"]["status"] == "pending"
    assert by["app/booking_status.py"]["status"] == "approved", "untouched files keep their approval"


@pytest.mark.req("ENV-60", "ENV-62", "ENV-42")
def test_a_regenerated_class_keeps_what_a_repair_added(tmp_path):
    """ADR 0028, live run 2026-12-05: CR-001 regenerated the crossword's classes from the bare design skeleton and
    lost the constructors the RepairAgent had added; the next repair had to add them again."""
    import copy
    from tests.fakes_design import FULL
    revised = copy.deepcopy(FULL)
    revised["classes"]["classes"][0]["attributes"].append({"name": "floor", "type": "int"})
    m, run, t = at(tmp_path, ("P1", "P2"), phases=("P1", "P2", "P4"), **{"design.all": [FULL, revised]})
    view = to_gate(m, run, "P4")
    root = Path(view.values["project_root"]) / "03-code"
    for i in view.gate["items"][:-1]:  # the run stays at the P4 gate
        m.resume(run, {"action": "approve_item", "item": i["key"]})
        view = to_gate(m, run, "P4")
    service = root / "app" / "booking_service.py"
    service.write_text(service.read_text() + "\n    def _repaired_helper(self):\n        return 'added by a repair'\n")
    room = root / "app" / "room.py"
    room.write_text(room.read_text() + "\n    def _room_helper(self):\n        return 'kept'\n")
    m.resume(run, {"action": "change_earlier", "fields": {"target": "class"}, "feedback": "Rooms have a floor"})
    to_gate(m, run, "P2")
    approve_design(m, run)
    view = to_gate(m, run, "P4")
    assert "floor" in room.read_text(), "the design change is in the code"
    assert "_room_helper" in room.read_text() and "_repaired_helper" in service.read_text(), \
        "what the repair added survives the regeneration"
    regen = next(c["messages"][1]["content"] for c in t.calls
                 if c["prompt"] == "code.all" and "The design changed" in c["messages"][1]["content"])
    assert "This is a CHANGE of the existing app" in regen
    assert "floor: int  # trace:" in regen, "the agent sees the file already in the new design's structure"


@pytest.mark.req("ENV-60", "ENV-62")
def test_only_tests_whose_requirement_changed_are_rewritten():
    """Room booking film, CR-004: one changed requirement rewrote all 22 test modules (18 minutes), because the
    design rounds touched the use cases every test traces to. Those tests run again instead."""
    from env.orchestrator.graph import requirement_changed
    assert requirement_changed("suspect: REQ-005 changed (CR-004)")
    assert requirement_changed("suspect: AC-012 changed (CR-004)")
    assert not requirement_changed("suspect: UC-003 changed (CR-004)")
    assert not requirement_changed("suspect: SEQ-002 changed (CR-004 (P3 F1, F2))")
    assert requirement_changed("suspect: uses Room, which changed (CR-004)"), "a class it calls changed"


@pytest.mark.req("ENV-60", "ENV-61")
def test_the_design_re_check_is_told_what_changed_not_only_that_it_changed(tmp_path):
    """Tic-tac-toe run 2026-12-11: the re-check said "REQ-014 changed"; the DesignAgent wrote "the new text of REQ-014
    is not in the context", guessed the opposite meaning and filed a ticket against the requirement."""
    m, run, t = at(tmp_path, ("P1", "P2", "P4"))
    to_gate(m, run, "P5")
    calls_before = len(t.calls)
    m.resume(run, {"action": "change_earlier", "fields": {"target": "REQ-002"}, "feedback": "The limit is 3 h"})
    to_gate(m, run, "P1")
    m.resume(run, {"action": "approve_item", "item": "REQ-002"})
    to_gate(m, run, "P2")
    [ask] = [c["messages"][1]["content"] for c in t.calls[calls_before:] if c["prompt"] == "design.all"]
    assert "What changed in the requirements" in ask
    part = ask.split("What changed in the requirements", 1)[1]
    assert "REQ-002" in part and "before:" in part and "now:" in part
    assert "Booking lasts at most 3 h" in part.split("now:", 1)[1], "the new text is in the notice"
