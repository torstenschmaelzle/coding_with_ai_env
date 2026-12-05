"""P3 design refinement (ADR 0020): after the design is approved, the DesignCritic reviews it; the developer ticks
findings, which are applied as a design change set (ADR 0017) and reviewed in P2; P3 repeats until the developer
approves, then P4 generates the code from the refined design."""

import copy

import pytest

from env.artefacts.store import ArtefactStore
from env.orchestrator.runner import RunManager
from tests.fakes import DRAFT, NO_QUESTIONS, scripted_llm
from tests.fakes_design import ALL, CLASSES
from tests.orchestrator.test_p1_flow import to_gate
from tests.orchestrator.test_p2_flow import approve_design

GOD_CLASS = {"kind": "unclear_responsibility", "view": "classes", "elements": ["CLS-003"], "requirements": [],
             "why": "BookingService books, lists and should also cancel, but cancel sits on Booking",
             "suggestion": "Give BookingService a cancel_booking operation that delegates to Booking.cancel"}
UNCOVERED = {"kind": "uncovered_requirement", "view": "use_cases", "elements": [], "requirements": ["REQ-003"],
             "why": "REQ-003 (fast) is realised by no element", "suggestion": "Note the response time on Book room"}
FINDINGS, NONE = {"findings": [GOD_CLASS, UNCOVERED]}, {"findings": []}

WITH_CANCEL = copy.deepcopy(CLASSES)
WITH_CANCEL["classes"][2]["operations"].append(
    {"name": "cancel_booking", "params": [{"name": "booking", "type": "Booking"}], "returns": {"type": "bool"},
     "rule_ids": ["BR-001"]})
ASSESS = {"views": [{"view": "classes", "request": "add cancel_booking to BookingService"}],
          "reason": "the critique asks for an operation on BookingService"}


def at_p3(tmp_path, script, phases=("P1", "P2", "P3")):
    llm, t = scripted_llm(tmp_path, {"requirements.clarify": [NO_QUESTIONS], "requirements.draft": [DRAFT],
                                     "requirements.check": [{"conflicts": []}], **ALL, **script})
    m = RunManager(tmp_path / "home", llm, phases=phases)
    run = m.start("Room booking", "Students book rooms.")
    to_gate(m, run, "P1")
    m.resume(run, {"action": "approve"})
    to_gate(m, run, "P2")
    approve_design(m, run, stop_at_p3=True)
    return m, run, t, to_gate(m, run, "P3")


@pytest.mark.req("ENV-23", "ENV-02")
def test_the_approved_design_is_critiqued_before_any_code(tmp_path):
    m, run, t, view = at_p3(tmp_path, {"design.critique": [FINDINGS]})
    g = view.gate
    assert g["phase"] == "P3" and g["round"] == 1
    assert [f["kind"] for f in g["findings"]] == ["unclear_responsibility", "uncovered_requirement"]
    assert g["findings"][0]["key"] == "F1" and g["findings"][0]["elements"] == ["CLS-003"]
    assert [c["prompt"] for c in t.calls].count("design.critique") == 1
    assert view.values.get("design_commit"), "the design was committed before the critique"


@pytest.mark.req("ENV-23", "ENV-02")
def test_approving_p3_ends_the_refinement(tmp_path):
    m, run, _, _ = at_p3(tmp_path, {"design.critique": [FINDINGS]})
    m.resume(run, {"action": "approve"})
    m.wait(run)
    v = m.view(run)
    assert v.status == "done" and v.values.get("p3_done")


@pytest.mark.req("ENV-22", "ENV-23", "ENV-06")
def test_a_ticked_finding_becomes_a_design_change_reviewed_in_p2_then_p3_again(tmp_path):
    m, run, t, view = at_p3(tmp_path, {"design.critique": [FINDINGS, NONE], "design.assess": [ASSESS],
                                       "design.classes": [CLASSES, WITH_CANCEL]})
    root = view.values["project_root"]
    ids_before = set(ArtefactStore(root).load().classes)
    m.resume(run, {"action": "apply", "items": ["F1"], "feedback": "keep it small"})
    v = to_gate(m, run, "P2")
    assert any(i["status"] != "approved" for i in v.gate["items"]), "the changed diagram is reviewed again"
    asked = next(c for c in t.calls if c["prompt"] == "design.assess")["messages"][1]["content"]
    assert "cancel_booking" in asked and "keep it small" in asked and "REQ-003" not in asked, "only F1 was ticked"
    approve_design(m, run, stop_at_p3=True)
    v = to_gate(m, run, "P3")
    assert v.gate["round"] == 2 and v.gate["findings"] == []
    model = ArtefactStore(root).load()
    assert ids_before <= set(model.classes), "every class keeps its ID"
    assert any(o.name == "cancel_booking" for o in model.classes["CLS-003"].operations)
    cid = next(iter(model.changes))
    assert model.changes[cid].state == "closed" and model.changes[cid].kind == "design", "recorded, then closed"
    assert v.values.get("ticket") in (None, ""), "no ticket left open: P4 must generate all code"


@pytest.mark.req("ENV-05")
def test_apply_with_nothing_ticked_stays_at_p3(tmp_path):
    m, run, t, _ = at_p3(tmp_path, {"design.critique": [FINDINGS]})
    m.resume(run, {"action": "apply", "items": []})
    v = to_gate(m, run, "P3")
    assert v.gate["round"] == 1 and "Tick at least one finding" in v.gate.get("notice", "")
    assert [c["prompt"] for c in t.calls].count("design.critique") == 1, "no new critique for nothing"


@pytest.mark.req("ENV-02")
def test_without_p3_the_design_goes_straight_to_code(tmp_path):
    from tests.fakes_code import CodeAwareTransport, script as code_script
    from env.llm.client import LLMClient
    from env.llm.config import LLMConfig
    t = CodeAwareTransport({"requirements.clarify": [NO_QUESTIONS], "requirements.draft": [DRAFT],
                            "requirements.check": [{"conflicts": []}], **ALL, **code_script()})
    m = RunManager(tmp_path / "home", LLMClient(LLMConfig(api_key="x", mode="live", cache_path=tmp_path / "l.sqlite"), t),
                   phases=("P1", "P2", "P4"))
    run = m.start("Room booking", "Students book rooms.")
    to_gate(m, run, "P1")
    m.resume(run, {"action": "approve"})
    to_gate(m, run, "P2")
    approve_design(m, run, stop_at_p3=True)
    to_gate(m, run, "P4")
    assert "design.critique" not in [c["prompt"] for c in t.calls]


@pytest.mark.req("ENV-02", "ENV-23")
def test_a_headless_run_passes_p3_by_approving(tmp_path):
    from env.orchestrator.headless import drive
    llm, _ = scripted_llm(tmp_path, {"requirements.clarify": [NO_QUESTIONS], "requirements.draft": [DRAFT],
                                     "requirements.check": [{"conflicts": []}], **ALL,
                                     "design.critique": [FINDINGS]})
    m = RunManager(tmp_path / "home", llm, phases=("P1", "P2", "P3"))
    out = drive(m, m.start("Room booking", "Students book rooms."), {}, timeout=60)
    assert out.status == "done" and any(s.startswith("P3: approve") for s in out.steps)


@pytest.mark.req("ENV-05", "ENV-23")
def test_a_finding_that_changes_nothing_returns_to_p3_with_a_notice(tmp_path):
    m, run, _, view = at_p3(tmp_path, {"design.critique": [FINDINGS], "design.assess": [ASSESS],
                                       "design.classes": [CLASSES, CLASSES]})  # the revision returns the same view
    m.resume(run, {"action": "apply", "items": ["F1"]})
    v = to_gate(m, run, "P3")
    assert "changed nothing" in v.gate["notice"] and v.gate["round"] == 1
    t = next(iter(ArtefactStore(view.values["project_root"]).load().changes.values()))
    assert t.state == "rejected", "the attempt is recorded, not left open"


@pytest.mark.req("ENV-05", "ENV-23")
def test_every_call_of_a_run_is_booked_to_it_and_a_finding_to_its_ticket(tmp_path):
    m, run, t, view = at_p3(tmp_path, {"design.critique": [FINDINGS, NONE], "design.assess": [ASSESS],
                                       "design.classes": [CLASSES, WITH_CANCEL]})
    m.resume(run, {"action": "apply", "items": ["F1"]})
    to_gate(m, run, "P2")
    approve_design(m, run, stop_at_p3=True)
    to_gate(m, run, "P3")
    u = m.llm.ledger.run_usage(run)
    assert u["total"]["calls"] == len(t.calls), "no call of the run is missing (sequences run in a pool)"
    assert {"P1", "P2", "P3"} <= set(u["phases"])
    cid = next(iter(ArtefactStore(view.values["project_root"]).load().changes))
    assert list(u["tickets"]) == [cid]
    assert u["tickets"][cid]["calls"] >= 2, "the change-set assessment and the class revision fix the ticket"


NEW_ELSEWHERE = {"kind": "naming", "view": "classes", "elements": ["CLS-001"], "requirements": [],
                 "why": "Room is a vague name", "suggestion": "Call it StudyRoom"}


@pytest.mark.req("ENV-23", "NFR-06")
def test_after_applying_the_next_round_only_verifies_what_was_applied(tmp_path):
    """2026-12-05: a critic asked again finds something new every time. Round 2 gets the applied findings and
    the elements they changed, and a new finding about anything else is left out by code."""
    still_open = {**GOD_CLASS, "why": "cancel_booking still missing on BookingService"}
    m, run, t, view = at_p3(tmp_path, {"design.critique": [FINDINGS, {"findings": [still_open, NEW_ELSEWHERE]}],
                                       "design.assess": [ASSESS], "design.classes": [CLASSES, WITH_CANCEL]})
    m.resume(run, {"action": "apply", "items": ["F1"]})
    to_gate(m, run, "P2")
    approve_design(m, run, stop_at_p3=True)
    v = to_gate(m, run, "P3")
    asked = [c for c in t.calls if c["prompt"] == "design.critique"][1]["messages"][1]["content"]
    assert "Findings applied in the last round" in asked and "cancel_booking" in asked
    assert "first round" not in asked.split("Findings applied in the last round")[1]
    assert [f["why"] for f in v.gate["findings"] if f["source"] == "critic"] == [still_open["why"]], \
        "the naming finding about another class is not part of verifying"


@pytest.mark.req("ENV-23", "NFR-06")
def test_the_refinement_ends_after_three_rounds(tmp_path):
    rounds = [FINDINGS, FINDINGS, FINDINGS]
    m, run, t, view = at_p3(tmp_path, {"design.critique": rounds, "design.assess": [ASSESS] * 3,
                                       "design.classes": [CLASSES, WITH_CANCEL, CLASSES, WITH_CANCEL]})
    for _ in range(2):
        m.resume(run, {"action": "apply", "items": ["F1"]})
        to_gate(m, run, "P2")
        approve_design(m, run, stop_at_p3=True)
        v = to_gate(m, run, "P3")
    assert v.gate["round"] == 3 and "apply" not in v.gate["options"] and "approve" in v.gate["options"]
