"""Lean mode (ENV_LEAN=1, the default outside the tests): the whole design in one call, findings that inform
instead of block, one fault-judged fix attempt, refinement in two calls.

Room booking run 2026-12-05: per-view calls, a sequence per use case, an LLM conflict check per change and
stacked repair loops spent 2.6 M tokens in P2; a rule finding the design did not have (L6 read "Booking" in an
error message) was sent back three times and stopped the run."""
import copy

import pytest

from env.artefacts.store import ArtefactStore
from env.orchestrator.runner import RunManager
from tests.fakes import DRAFT, NO_QUESTIONS, scripted_llm
from tests.fakes_design import FULL
from tests.orchestrator.test_p1_flow import to_gate

CONTRADICTION = copy.deepcopy(FULL)  # book() declares Booking, the sequence answers with a Room: an L6 finding
CONTRADICTION["sequences"]["sequences"][0]["messages"].insert(
    1, {"source": "svc", "target": "s", "kind": "return", "args": "Room"})
def disputed(messages):
    """The agent disputes the finding it was asked about, naming it by the key the request gives in brackets."""
    import re
    key = re.search(r"\[(L6:[^\]]+)\]", messages[1]["content"]).group(1)
    return {**CONTRADICTION, "verdicts": [{"finding": key, "fault": "check",
                                            "reason": "the arrow answers the actor, not the call"}]}
REQ_FAULT = {**copy.deepcopy(FULL), "verdicts": [
    {"finding": "L6 Book room", "fault": "requirement", "reason": "REQ-002 contradicts REQ-001 on the slot length"}]}
GOD_CLASS = {"kind": "unclear_responsibility", "view": "classes", "elements": ["CLS-003"], "requirements": [],
             "why": "cancel sits on Booking", "suggestion": "Give BookingService a cancel_booking operation"}
WITH_CANCEL = copy.deepcopy(FULL)
WITH_CANCEL["classes"]["classes"][2]["operations"].append({"name": "cancel_booking", "params": []})


@pytest.fixture(autouse=True)
def lean(monkeypatch):
    monkeypatch.setenv("ENV_LEAN", "1")


def at_p2(tmp_path, design_answers, extra=None, phases=("P1", "P2", "P3")):
    llm, t = scripted_llm(tmp_path, {"requirements.clarify": [NO_QUESTIONS], "requirements.draft": [DRAFT],
                                     "requirements.check": [{"conflicts": []}], "design.all": design_answers,
                                     "design.critique": [{"findings": []}], **(extra or {})})
    m = RunManager(tmp_path / "home", llm, phases=phases)
    run = m.start("Room booking", "Students book rooms.")
    to_gate(m, run, "P1")
    m.resume(run, {"action": "approve"})
    return m, run, t, to_gate(m, run, "P2")


def design_calls(t):
    return [c["prompt"] for c in t.calls if c["prompt"].startswith("design.")]


@pytest.mark.req("ENV-20", "ENV-02")
def test_the_first_design_is_one_call_and_one_review(tmp_path):
    m, run, t, v = at_p2(tmp_path, [FULL])
    assert design_calls(t) == ["design.all"]
    assert {x["view"] for x in v.gate["views"]} == {"use_cases", "domain", "classes", "sequences", "states",
                                                     "deployment"}, "every view in the first gate"
    m.resume(run, {"action": "approve"})
    v = to_gate(m, run, "P3")
    assert design_calls(t) == ["design.all", "design.critique"]


@pytest.mark.req("ENV-23", "NFR-06")
def test_a_finding_gets_one_fault_judged_attempt_and_never_blocks(tmp_path):
    m, run, t, v = at_p2(tmp_path, [CONTRADICTION, disputed])
    assert any(i.get("findings") for i in v.gate["items"]), "the finding is shown"
    m.resume(run, {"action": "approve"})
    to_gate(m, run, "P3")  # approved despite the finding that is left
    assert design_calls(t).count("design.all") == 2, "exactly one attempt, then approved"
    asked = [c for c in t.calls if c["prompt"] == "design.all"][1]["messages"][1]["content"]
    assert "L6" in asked and "verdicts" in asked
    model = ArtefactStore(m.view(run).values["project_root"]).load()
    kept = [d for d in model.deviations.values() if "disputed by the DesignAgent" in (d.description or "")]
    assert kept, "a disputed finding is recorded with the agent's reason"
    assert kept[0].finding.startswith("L6:"), "by its key, so it is not reported again"
    v = m.view(run)
    assert not any(f.startswith("L6") for f in (v.gate.get("findings") or []) for f in [f.get("why", "")]), \
        "the disputed finding does not come back in P3"


@pytest.mark.req("ENV-23", "ENV-06")
def test_a_requirement_at_fault_becomes_a_requirement_ticket(tmp_path):
    m, run, t, _ = at_p2(tmp_path, [CONTRADICTION, REQ_FAULT])
    m.resume(run, {"action": "approve"})
    to_gate(m, run, "P3")
    model = ArtefactStore(m.view(run).values["project_root"]).load()
    tickets = [c for c in model.changes.values() if c.kind == "requirement"]
    assert tickets and "REQ-002 contradicts REQ-001" in tickets[0].text, "the DesignAgent never edits requirements"
    assert all(r.status == "approved" for r in model.requirements.values())


@pytest.mark.req("ENV-22", "ENV-23")
def test_refinement_is_one_review_and_one_apply_call(tmp_path):
    m, run, t, _ = at_p2(tmp_path, [FULL, WITH_CANCEL], {"design.critique": [{"findings": [GOD_CLASS]}]})
    m.resume(run, {"action": "approve"})
    to_gate(m, run, "P3")
    m.resume(run, {"action": "apply", "items": ["F1"]})
    to_gate(m, run, "P2")
    m.resume(run, {"action": "approve"})
    m.wait(run)
    v = m.view(run)
    assert v.status == "done" and v.values.get("p3_done")
    assert design_calls(t) == ["design.all", "design.critique", "design.all"], "no second critique round"
    model = ArtefactStore(v.values["project_root"]).load()
    assert any(o.name == "cancel_booking" for o in model.classes["CLS-003"].operations)


@pytest.mark.req("ENV-22", "ENV-20")
def test_a_change_asked_on_a_diagram_is_one_call_over_the_whole_design(tmp_path):
    m, run, t, v = at_p2(tmp_path, [FULL, WITH_CANCEL])
    root = v.values["project_root"]
    ids_before = set(ArtefactStore(root).load().classes)
    m.resume(run, {"action": "change_item", "item": "class", "feedback": "BookingService also cancels"})
    v = to_gate(m, run, "P2")
    assert design_calls(t) == ["design.all", "design.all"], "no per-view call, no assessment, no conflict check"
    model = ArtefactStore(root).load()
    assert set(model.classes) == ids_before, "every class keeps its ID"
    assert any(o.name == "cancel_booking" for o in model.classes["CLS-003"].operations)
    assert v.gate["items"] and any(i["status"] != "approved" for i in v.gate["items"]), "the change is reviewed"


def renamed_actor():
    """The change renames the actor: between the use case view and the sequence view the old sequence points at an
    actor that is gone (run 2026-12-05: "MSG-001 refers to PAR-001, which does not exist", the change was lost)."""
    d = copy.deepcopy(FULL)
    d["use_cases"]["actors"][0]["name"] = "Member"
    return d


@pytest.mark.req("ENV-22", "ENV-24")
def test_a_change_is_validated_as_a_whole_not_view_by_view(tmp_path):
    m, run, t, v = at_p2(tmp_path, [FULL, renamed_actor()])
    m.resume(run, {"action": "change_item", "item": "use_case", "feedback": "call the student a member"})
    to_gate(m, run, "P2")
    model = ArtefactStore(v.values["project_root"]).load()
    assert sorted(a.name for a in model.actors.values()) == ["Member", "Staff"], "the change was applied"
    seq = next(iter(model.sequences.values()))
    assert seq.participants[0].ref in model.actors, "the sequence follows the renamed actor"
    assert design_calls(t) == ["design.all", "design.all"], "no repair call was needed"


def reworded():
    """The same design, every class described in other words (what a whole-design call does by itself)."""
    d = copy.deepcopy(FULL)
    for c in d["classes"]["classes"]:
        c["description"] = (c.get("description") or "") + " (worded differently)"
    return d


@pytest.mark.req("ENV-22", "ENV-61")
def test_reworded_prose_is_not_a_change_that_reaches_review_or_code(tmp_path):
    """Kaffeekasse 2026-12-05: a TWINT payment change regenerated ten unrelated classes whose descriptions the
    one-call design had merely reworded."""
    from env.artefacts.ops import Change
    assert not Change("update", "class", "CLS-001", "", {"name": "Room", "description": "a room"},
                      {"name": "Room", "description": "a bookable room"}).substantive
    assert Change("update", "class", "CLS-001", "", {"name": "Room", "operations": []},
                  {"name": "Room", "operations": [{"name": "close"}]}).substantive
    m, run, t, v = at_p2(tmp_path, [FULL, reworded()])
    m.resume(run, {"action": "approve_item", "item": "class"})
    to_gate(m, run, "P2")
    m.resume(run, {"action": "change_item", "item": "class", "feedback": "describe the classes more clearly"})
    v = to_gate(m, run, "P2")
    cls = next(i for i in v.gate["items"] if i["key"] == "class")
    assert cls["status"] == "approved", "nothing substantive changed: the approval stands"
    model = ArtefactStore(v.values["project_root"]).load()
    assert all(c.description.endswith("(worded differently)") for c in model.classes.values()), \
        "the new wording is kept in the model"


@pytest.mark.req("ENV-60", "ENV-62", "ENV-22")
def test_a_design_ticket_without_a_target_makes_its_one_call(tmp_path, monkeypatch):
    """Kaffeekasse video 2026-12-05: "split the service" ended at once with "the DesignAgent changed nothing" —
    lean mode took the one call as already made, as it is for a change asked on a diagram."""
    from functools import partial

    from env.agents.code import CodeAgent
    from env.agents.test import TestAgent
    from tests.orchestrator.test_tickets import deployed
    # the run up to P6 is scripted per class and per requirement; what is tested here is the design ticket
    monkeypatch.setattr("env.orchestrator.runner.CodeAgent", partial(CodeAgent, one_call=False))
    monkeypatch.setattr("env.orchestrator.runner.TestAgent", partial(TestAgent, one_call=False))
    m, run, v, t = deployed(tmp_path, **{"design.all": [FULL, WITH_CANCEL], "design.critique": [{"findings": []}]})
    root = v.values["project_root"]
    m.resume(run, {"action": "open_ticket", "fields": {"kind": "design"}, "feedback": "BookingService also cancels"})
    to_gate(m, run, "P7")
    m.resume(run, {"action": "work_ticket", "item": "CR-001"})
    v = to_gate(m, run, "P2")
    assert [c for c in design_calls(t) if c == "design.all"] == ["design.all"] * 2, "exactly one call for the ticket"
    model = ArtefactStore(root).load()
    assert any(o.name == "cancel_booking" for o in model.classes["CLS-003"].operations)
    assert model.changes["CR-001"].state == "fixing" and model.changes["CR-001"].impact
    assert " 0 view(s)" not in model.changes["CR-001"].impact_summary, model.changes["CR-001"].impact_summary
    assert any(i["mark"] for i in v.gate["items"]), "the changed diagram is marked for review"
