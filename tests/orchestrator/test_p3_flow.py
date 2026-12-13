"""P3 design refinement (ADR 0020): after the design is approved, the DesignCritic reviews it; the developer ticks
findings, which are applied as a design change set (ADR 0017) and reviewed in P2; P3 repeats until the developer
approves, then P4 generates the code from the refined design."""

import copy

import pytest

from env.artefacts.store import ArtefactStore
from env.orchestrator.runner import RunManager
from tests.fakes import DRAFT, NO_QUESTIONS, scripted_llm
from tests.fakes_design import ALL, FULL
from tests.orchestrator.test_p1_flow import to_gate
from tests.orchestrator.test_p2_flow import approve_design

from tests.render.test_views import design  # noqa: E402,F401  (fixture)

GOD_CLASS = {"kind": "unclear_responsibility", "view": "classes", "elements": ["CLS-003"], "requirements": [],
             "why": "BookingService books, lists and should also cancel, but cancel sits on Booking",
             "suggestion": "Give BookingService a cancel_booking operation that delegates to Booking.cancel"}
UNCOVERED = {"kind": "uncovered_requirement", "view": "use_cases", "elements": [], "requirements": ["REQ-003"],
             "why": "REQ-003 (fast) is realised by no element", "suggestion": "Note the response time on Book room"}
FINDINGS, NONE = {"findings": [GOD_CLASS, UNCOVERED]}, {"findings": []}

WITH_CANCEL = copy.deepcopy(FULL)
WITH_CANCEL["classes"]["classes"][2]["operations"].append(
    {"name": "cancel_booking", "params": [{"name": "booking", "type": "Booking"}], "returns": {"type": "bool"},
     "rule_ids": ["BR-001"]})
APPLY = {"design.all": [FULL, WITH_CANCEL]}  # the first design, then the one call that applies the findings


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
    m, run, t, view = at_p3(tmp_path, {"design.critique": [FINDINGS, NONE], **APPLY})
    root = view.values["project_root"]
    ids_before = set(ArtefactStore(root).load().classes)
    m.resume(run, {"action": "apply", "items": ["F1"], "feedback": "keep it small"})
    v = to_gate(m, run, "P2")
    assert any(i["status"] != "approved" for i in v.gate["items"]), "the changed diagram is reviewed again"
    asked = [c for c in t.calls if c["prompt"] == "design.all"][-1]["messages"][1]["content"]
    request = asked.split("Change request / findings to handle", 1)[1]
    assert "cancel_booking" in request and "keep it small" in request and "REQ-003" not in request, "only F1"
    approve_design(m, run, stop_at_p3=True)
    m.wait(run)
    v = m.view(run)
    critiques = [c["messages"][1]["content"] for c in t.calls if c["prompt"] == "design.critique"]
    assert len(critiques) == 2 and "ONLY these elements changed" in critiques[1], "round 2 reviews the change"
    assert "CLS-003" in critiques[1].split("Scope:", 1)[1].split("\n", 1)[0]
    assert v.status == "done", "round 2 found nothing: refinement ends without another gate (ADR 0035)"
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
    m, run, _, view = at_p3(tmp_path, {"design.critique": [FINDINGS], "design.all": [FULL]})  # the same design
    m.resume(run, {"action": "apply", "items": ["F1"]})
    v = to_gate(m, run, "P3")
    assert "changed nothing" in v.gate["notice"] and v.gate["round"] == 1
    t = next(iter(ArtefactStore(view.values["project_root"]).load().changes.values()))
    assert t.state == "rejected", "the attempt is recorded, not left open"


@pytest.mark.req("ENV-05", "ENV-23")
def test_every_call_of_a_run_is_booked_to_it_and_a_finding_to_its_ticket(tmp_path):
    m, run, t, view = at_p3(tmp_path, {"design.critique": [FINDINGS, NONE], **APPLY})
    m.resume(run, {"action": "apply", "items": ["F1"]})
    to_gate(m, run, "P2")
    approve_design(m, run, stop_at_p3=True)
    m.wait(run)
    u = m.llm.ledger.run_usage(run)
    assert u["total"]["calls"] == len(t.calls), "no call of the run is missing (sequences run in a pool)"
    assert {"P1", "P2", "P3"} <= set(u["phases"])
    cid = next(iter(ArtefactStore(view.values["project_root"]).load().changes))
    assert list(u["tickets"]) == [cid]
    assert u["tickets"][cid]["calls"] >= 2, "the one design call and the scoped critique belong to the ticket"


NEW_ELSEWHERE = {"kind": "naming", "view": "classes", "elements": ["CLS-001"], "requirements": [],
                 "why": "Room is a vague name", "suggestion": "Call it StudyRoom"}


@pytest.mark.req("ENV-23", "NFR-06")
def test_after_applying_the_next_round_only_reviews_what_changed(tmp_path):
    """2026-12-05: a critic asked again finds something new every time. A later round reviews only what the
    applied findings changed and its direct neighbours; a finding about anything else is left out by code."""
    still_open = {**GOD_CLASS, "kind": "naming", "why": "cancel_booking reads oddly next to Booking.cancel"}
    elsewhere = {**NEW_ELSEWHERE, "elements": ["ENM-001"], "why": "BookingStatus is a vague name"}
    m, run, t, view = at_p3(tmp_path, {"design.critique": [FINDINGS, {"findings": [still_open, elsewhere]}], **APPLY})
    m.resume(run, {"action": "apply", "items": ["F1"]})
    to_gate(m, run, "P2")
    approve_design(m, run, stop_at_p3=True)
    v = to_gate(m, run, "P3")
    assert v.gate["round"] == 2 and v.gate["max_rounds"] == 3
    assert [f["why"] for f in v.gate["findings"] if f["source"] == "critic"] == [still_open["why"]], \
        "the finding about an element the change did not touch is not part of the round"


@pytest.mark.req("ENV-23", "NFR-06")
def test_the_refinement_ends_after_three_rounds(tmp_path):
    rounds = [{"findings": [{**GOD_CLASS, "kind": k}]} for k in ("unclear_responsibility", "naming", "missing_element")]
    m, run, t, view = at_p3(tmp_path, {"design.critique": rounds, "design.all": [FULL, WITH_CANCEL, FULL, WITH_CANCEL]})
    for _ in range(2):
        m.resume(run, {"action": "apply", "items": ["F1"]})
        to_gate(m, run, "P2")
        approve_design(m, run, stop_at_p3=True)
        v = to_gate(m, run, "P3")
    assert v.gate["round"] == 3
    m.resume(run, {"action": "apply", "items": ["F1"]})
    to_gate(m, run, "P2")
    approve_design(m, run, stop_at_p3=True)
    m.wait(run)
    assert len([c for c in t.calls if c["prompt"] == "design.critique"]) == 3, "no fourth round"


@pytest.mark.req("ENV-23", "NFR-06")
def test_an_applied_finding_is_not_raised_again_in_the_next_round(tmp_path):
    """Spec D8: "AC-006 Invalid date" and "only one sequence" came back in every round."""
    again = {**GOD_CLASS, "why": "BookingService still mixes booking and cancelling"}
    m, run, t, view = at_p3(tmp_path, {"design.critique": [FINDINGS, {"findings": [again]}], **APPLY})
    m.resume(run, {"action": "apply", "items": ["F1"]})
    to_gate(m, run, "P2")
    approve_design(m, run, stop_at_p3=True)
    m.wait(run)
    v = m.view(run)
    assert v.status == "done", "the only finding of round 2 was decided: nothing left, refinement ends"
    assert "unclear_responsibility:CLS-003" in v.values["p3_decided"]
    assert any("already decided" in e["msg"] for e in m.events(run))


@pytest.mark.req("ENV-23")
def test_dismissed_findings_not_raised_in_next_round(tmp_path):
    m, run, _, view = at_p3(tmp_path, {"design.critique": [FINDINGS]})
    m.resume(run, {"action": "approve"})
    m.wait(run)
    decided = m.view(run).values["p3_decided"]
    assert set(decided) == {"unclear_responsibility:CLS-003", "uncovered_requirement:REQ-003"}


POLISH = {"kind": "inconsistency", "view": "use_cases", "elements": ["CLS-003"], "requirements": [],
          "why": "UC-002 includes UC-004 where an extend would read better", "suggestion": "Make it an extend",
          "affects_app": False}


@pytest.mark.req("ENV-23", "ENV-02")
def test_refinement_ends_when_no_finding_matters_for_the_app(tmp_path):
    """Tic-tac-toe 2026-12-11: every refinement ran into its 3-round cap (8/6/5, 5/5/4, 6/5/6 findings); by round 3
    the critic asked for include/extend arrows and Java-style getters. A finding the critic marks as not affecting
    the app is a note: a round with nothing else ends the refinement, here after round 2."""
    m, run, t, view = at_p3(tmp_path, {"design.critique": [FINDINGS, {"findings": [POLISH]}], **APPLY})
    m.resume(run, {"action": "apply", "items": ["F1"]})
    to_gate(m, run, "P2")
    approve_design(m, run, stop_at_p3=True)
    m.wait(run)
    v = m.view(run)
    assert v.status == "done", "no gate for a round with only diagram notes"
    notes = [e["msg"] for e in m.events(run) if e.get("phase") == "P3" and "diagram only" in e["msg"]]
    assert notes and "include" in notes[0], notes


@pytest.mark.req("ENV-23", "ENV-02")
def test_a_new_design_with_only_diagram_notes_goes_on_to_the_code(tmp_path):
    llm, t = scripted_llm(tmp_path, {"requirements.clarify": [NO_QUESTIONS], "requirements.draft": [DRAFT],
                                     "requirements.check": [{"conflicts": []}], **ALL,
                                     "design.critique": [{"findings": [POLISH]}]})
    m = RunManager(tmp_path / "home", llm, phases=("P1", "P2", "P3"))
    run = m.start("Room booking", "Students book rooms.")
    to_gate(m, run, "P1")
    m.resume(run, {"action": "approve"})
    to_gate(m, run, "P2")
    approve_design(m, run, stop_at_p3=True)
    m.wait(run)
    v = m.view(run)
    assert v.status == "done" and v.values.get("p3_done")


@pytest.mark.req("ENV-22", "ENV-23")
def test_inside_a_ticket_a_refinement_may_not_remove_a_class_no_finding_names():
    """Departure board 2026-12-12: three refinement rounds of a line-filter ticket removed four classes and renamed
    the clock; the code could not follow and P4 stopped. Such an update is undone and asked once more."""
    from types import SimpleNamespace as C

    from env.orchestrator.graph import unnamed_class_removals
    changes = [C(op="remove", kind="design_class", id="CLS-011"), C(op="remove", kind="design_class", id="CLS-003"),
               C(op="add", kind="design_class", id="CLS-030"), C(op="remove", kind="operation", id="OP-001")]
    assert unnamed_class_removals(changes, [GOD_CLASS]) == ["CLS-011"], "CLS-003 is named by the finding"
    assert unnamed_class_removals(changes, [UNCOVERED]) == ["CLS-003", "CLS-011"]
    assert unnamed_class_removals([], [GOD_CLASS]) == []



@pytest.mark.req("ENV-31")
def test_a_class_removed_through_the_real_store_is_found(design, tmp_path):
    """The kinds come from the store, not from the test: room booking rerun 2026-12-12 found the guard compared
    against "class" while the store says "design_class" — it had never fired in a run."""
    from env.artefacts.ops import ModelOp, ModelPatch
    from env.artefacts.store import ArtefactStore
    from env.orchestrator.graph import unnamed_class_removals
    s = ArtefactStore(tmp_path / "p")
    cid = next(iter(design.classes))
    applied = s.apply(ModelPatch(agent="DesignAgent", phase="P2",
                                 ops=[ModelOp(op="remove", kind="design_class", id=cid, reason="x")]), strict=False)
    assert unnamed_class_removals(applied.changes, [UNCOVERED]) == [cid]


@pytest.mark.req("ENV-31")
def test_a_member_dropped_by_a_refinement_answer_is_found(design):
    """Room booking rerun 2026-12-12 (CR-008, drift): the drift repair added Account.export_csv; the first
    refinement answer set Account's operations to [] and the design lost the method again."""
    from env.orchestrator.graph import unnamed_member_removals
    cid, c = next((k, v) for k, v in design.classes.items() if v.operations)
    after = design.model_copy(deep=True)
    after.classes[cid].operations = after.classes[cid].operations[1:]
    dropped = f"{c.name}.{c.operations[0].name}"
    assert unnamed_member_removals(design, after, [UNCOVERED]) == [dropped]
    assert unnamed_member_removals(design, after, [{**UNCOVERED, "elements": [cid]}]) == [], "named: may change"
    assert unnamed_member_removals(design, design, [UNCOVERED]) == []
