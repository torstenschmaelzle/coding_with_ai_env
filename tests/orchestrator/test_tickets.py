"""ADR 0015: maintenance runs on tickets kept in the project model."""

import subprocess
from pathlib import Path

import pytest

from env.artefacts.store import ArtefactStore
from env.llm.client import LLMClient
from env.llm.config import LLMConfig
from env.orchestrator.runner import RunManager
from tests.fakes import DRAFT, NO_QUESTIONS
from tests.fakes_code import WORKING_SERVICE, CodeAwareTransport, using
from tests.fakes_design import ALL
from tests.orchestrator.test_p1_flow import to_gate
from tests.orchestrator.test_p1_review import REVISED_R2
from tests.orchestrator.test_p2_flow import approve_design, approve_through


def deployed(tmp_path, service=None, **script):
    t = CodeAwareTransport({"requirements.clarify": [NO_QUESTIONS], "requirements.draft": [DRAFT],
                            "requirements.revise": [REVISED_R2], "requirements.check": [{"conflicts": []}], **ALL,
                            **script})
    llm = LLMClient(LLMConfig(api_key="x", mode="live", cache_path=tmp_path / "llm.sqlite"), t)
    m = RunManager(tmp_path / "home", llm, deploy_mode="local")
    run = m.start("Room booking", "Students book rooms.")
    with using(service or WORKING_SERVICE):  # generated tests pass, so P6 can be approved
        approve_through(m, run, ("P1", "P2", "P4", "P5", "P6"))
    return m, run, to_gate(m, run, "P7"), t


def forward(m, run, gates=("P1", "P2", "P4", "P5", "P6")):
    """Approve everything the change reopened, phase by phase, back to the ticket queue."""
    for _ in range(30):
        v = to_gate_any(m, run)
        if v.gate["gate"] == "P7":
            return v
        if v.gate["gate"] == "P2":
            approve_design(m, run)
        else:
            m.resume(run, {"action": "approve"})
    raise AssertionError("never came back to P7")


def to_gate_any(m, run):
    m.wait(run)
    v = m.view(run)
    assert v.status == "waiting", v
    return v


GROUPS_3H = {"changes": [
    {"action": "modify", "ref": "REQ-002", "reason": "groups may book longer",
     "requirement": {**{k: v for k, v in REVISED_R2.items() if k != "acceptance"},
                     "acceptance": [{"ref": "AC-002", "given": "a free room", "when": "a group books 4 h",
                                     "then": "the booking is rejected"}]}},
    {"action": "add", "reason": "the new group rule",
     "requirement": {"name": "Groups book rooms together", "description": "A group of students books one room.",
                     "kind": "functional", "priority": "must", "nfr_category": None, "flags": [],
                     "acceptance": [{"ref": None, "given": "a group of 3", "when": "it books a room",
                                     "then": "the booking lists all 3"}]}},
    {"action": "remove", "ref": "REQ-003", "reason": "replaced by the group rule"}],
    "questions": [], "fundamental": False, "reason": ""}


@pytest.mark.req("ENV-60", "ENV-61", "ENV-62", "C2")
def test_a_requirement_ticket_is_assessed_into_a_change_set_and_closes_when_deployed(tmp_path):
    """Number Guess run: a requirement ticket without "About" did nothing. ADR 0016: it is assessed."""
    m, run, view, t = deployed(tmp_path, **{"requirements.assess": [GROUPS_3H]})
    m.resume(run, {"action": "open_ticket", "fields": {"kind": "requirement"},
                   "feedback": "Groups book rooms together, up to 3 h"})  # no target: the agent finds it
    to_gate(m, run, "P7")
    with using(WORKING_SERVICE):  # code regenerated for the change works, so P6 can pass
        m.resume(run, {"action": "work_ticket", "item": "CR-001"})
        view = to_gate(m, run, "P1")
        _change_set_checks(view)
        m.resume(run, {"action": "approve"})
        view = to_gate(m, run, "P2")
        # the scripted design does not realise the new group requirement: the consistency pass says so (ADR 0017)
        uc = next(i for i in view.gate["items"] if i["key"] == "use_case")
        [f] = [f for f in uc["findings"] if f["rule"] == "COV-REQ"]
        assert uc["status"] == "finding" and "Groups book rooms together" in f["message"]
        m.resume(run, {"action": "accept_finding", "item": "use_case", "fields": {"finding": f["key"]},
                       "feedback": "groups are designed in the next iteration"})
        view = to_gate(m, run, "P2")
        assert next(i for i in view.gate["items"] if i["key"] == "use_case")["status"] != "finding"
        view = forward(m, run)
    root = view.values["project_root"]
    ticket = ArtefactStore(root).load().changes["CR-001"]
    assert ticket.state == "closed" and ticket.commit and ticket.impact_summary.endswith("untouched")
    assert ticket.impact, "the impact is recorded on the ticket"


def _change_set_checks(view):
    root = view.values["project_root"]
    model = ArtefactStore(root).load()
    assert model.requirements["REQ-002"].name == "Booking lasts at most 3 h", "modified, same ID"
    assert "REQ-003" not in model.requirements, "removed"
    new = next(r for r in model.requirements if model.requirements[r].name == "Groups book rooms together")
    ticket = model.changes["CR-001"]
    assert ticket.marks == {"REQ-002": "changed", new: "new", "REQ-003": "removed"}
    assert ticket.state == "fixing" and "1 changed, 1 new, 1 removed" in ticket.history[-1].note
    items = {i["key"]: i for i in view.gate["items"]}
    assert items["REQ-002"]["mark"] == "changed" and items[new]["mark"] == "new" and items["REQ-001"]["mark"] is None


@pytest.mark.req("ENV-60", "ENV-62")
def test_a_code_ticket_changes_its_file_and_goes_through_code_review(tmp_path):
    m, run, view, t = deployed(tmp_path)
    m.resume(run, {"action": "open_ticket", "fields": {"kind": "code", "target": "app/booking.py"},
                   "feedback": "cancel() must log the reason"})
    to_gate(m, run, "P7")
    calls = len(t.calls)
    m.resume(run, {"action": "work_ticket", "item": "CR-001"})
    view = to_gate(m, run, "P4")
    assert [c["prompt"] for c in t.calls[calls:]] == ["code.class"]
    assert "cancel() must log the reason" in t.calls[calls]["messages"][1]["content"]
    item = next(i for i in view.gate["items"] if i["key"] == "app/booking.py")
    assert item["status"] == "pending" and "CR-001" in item["note"]
    view = forward(m, run)
    assert view.gate["tickets"][0]["state"] == "closed"


@pytest.mark.req("ENV-60")
def test_a_rejected_ticket_stays_on_record(tmp_path):
    m, run, view, _ = deployed(tmp_path)
    m.resume(run, {"action": "open_ticket", "fields": {"kind": "design"}, "feedback": "Use microservices"})
    to_gate(m, run, "P7")
    m.resume(run, {"action": "reject_ticket", "item": "CR-001", "feedback": "out of scope"})
    view = to_gate(m, run, "P7")
    [t] = view.gate["tickets"]
    assert t["state"] == "rejected" and t["history"][-1]["note"] == "out of scope"


# ---------------------------------------------------------------- reproduce first (ADR 0015)
REPRODUCE_3H = {"name": "rejects a 2 h 20 min booking",
                "imports": ["from datetime import datetime", "from app.booking_service import BookingService",
                            "from app.room import Room"],
                "body": "svc = BookingService()\nwith pytest.raises(ValueError):\n"
                        "    svc.book(Room(name='A', capacity=2), datetime(2026, 1, 5, 10), datetime(2026, 1, 5, 12, 20))"}
FIX = {"classification": "CODE_BUG", "explanation": "book() never checks the duration",
       "file": "app/booking_service.py", "fix": "Raise ValueError when end - start is longer than 2 h"}


def buggy_deployed(tmp_path, monkeypatch, regression=REPRODUCE_3H):
    """A project whose BookingService allows 2 h 30 min instead of 2 h: the generated test (a 3 h booking) still
    passes, so it is deployed — the bug only shows when a developer books 2 h 20 min."""
    import copy
    import tests.fakes_code as fc
    buggy = copy.deepcopy(fc.WORKING_SERVICE)
    buggy["methods"][0]["body"] = buggy["methods"][0]["body"].replace("timedelta(hours=2)", "timedelta(hours=2, minutes=30)")
    m, run, view, t = deployed(tmp_path, service=buggy, **{"test.regression": [regression], "failure.analyse": [FIX]})
    monkeypatch.setattr(fc, "SERVICE", fc.WORKING_SERVICE)  # what the CodeAgent writes when asked to fix the class
    return m, run, view, t


@pytest.mark.req("ENV-42", "ENV-43", "ENV-60", "C7")
def test_a_bug_is_reproduced_by_a_failing_test_then_fixed_and_the_test_stays(tmp_path, monkeypatch):
    m, run, view, t = buggy_deployed(tmp_path, monkeypatch)
    root = Path(view.values["project_root"])
    assert "minutes=30" in (root / "03-code" / "app" / "booking_service.py").read_text(), "the bug"
    m.resume(run, {"action": "open_ticket", "fields": {"kind": "bug", "target": "REQ-002"},
                   "feedback": "A booking of 2 h 20 min is accepted; it must be rejected"})
    to_gate(m, run, "P7")
    m.resume(run, {"action": "work_ticket", "item": "CR-001"})

    view = to_gate(m, run, "P4")  # reproduced, fixed, now the developer reviews the changed file
    ticket = ArtefactStore(root).load().changes["CR-001"]
    states = [h.state for h in ticket.history]
    assert states[:2] == ["open", "reproduced"], "red first: the regression test failed on the buggy code"
    assert states[-1] == "verified" and ticket.regression_test
    tid = ticket.regression_test
    tc = ArtefactStore(root).load().tests[tid]
    assert tc.level == "regression" and tc.verifies == ["REQ-002"] and "CR-001" in tc.technique
    reg = root / "04-tests" / "regression" / "test_cr_001.py"
    assert f'@pytest.mark.trace("{tid}")' in reg.read_text()
    assert "minutes=30" not in (root / "03-code" / "app" / "booking_service.py").read_text(), "fixed"
    analyse = next(c for c in t.calls if c["prompt"] == "failure.analyse")["messages"][1]["content"]
    assert tid in analyse and "DID NOT RAISE" in analyse, "the analyst got the failing test"
    item = next(i for i in view.gate["items"] if i["key"] == "app/booking_service.py")
    assert item["status"] == "pending" and "CR-001" in item["note"]

    view = forward(m, run)
    ticket = ArtefactStore(root).load().changes["CR-001"]
    assert ticket.state == "closed" and ticket.commit
    assert reg.exists() and tid in ArtefactStore(root).load().tests, "the regression test stays"
    p5 = [e for e in m.events(run) if e["kind"] == "ticket_status"]
    assert any("reproduced" in e["msg"] for e in p5) and any("Closed CR-001" in e["msg"] for e in p5)


@pytest.mark.req("ENV-42", "ENV-60")
def test_a_bug_that_cannot_be_reproduced_goes_back_without_a_fix(tmp_path, monkeypatch):
    passes = dict(REPRODUCE_3H, body="assert True")  # the "regression test" passes on the current code
    m, run, view, t = buggy_deployed(tmp_path, monkeypatch, regression=passes)
    root = Path(view.values["project_root"])
    code = (root / "03-code" / "app" / "booking_service.py").read_text()
    m.resume(run, {"action": "open_ticket", "fields": {"kind": "bug"}, "feedback": "Something is off with bookings"})
    to_gate(m, run, "P7")
    m.resume(run, {"action": "work_ticket", "item": "CR-001"})
    view = to_gate(m, run, "P7")
    [ticket] = view.gate["tickets"]
    assert ticket["state"] == "cannot_reproduce" and "passes on the current code" in ticket["history"][-1]["note"]
    assert not [c for c in t.calls if c["prompt"] == "failure.analyse"], "no fix is attempted on a guess"
    assert (root / "03-code" / "app" / "booking_service.py").read_text() == code
    assert not (root / "04-tests" / "regression" / "test_cr_001.py").exists()
    assert not [x for x in ArtefactStore(root).load().tests.values() if x.level == "regression"]


@pytest.mark.req("ENV-42", "ENV-41")
def test_a_regression_test_runs_even_when_another_test_module_is_broken(tmp_path, monkeypatch):
    """Number Guess run: "could not be reproduced: the regression test did not run" — a broken generated module
    aborted the whole-folder pytest run before the regression test was collected."""
    m, run, view, t = buggy_deployed(tmp_path, monkeypatch)
    root = Path(view.values["project_root"])
    (root / "04-tests" / "test_req_001.py").write_text("def broken(:\n")  # a module that does not import
    m.resume(run, {"action": "open_ticket", "fields": {"kind": "bug", "target": "REQ-002"},
                   "feedback": "A booking of 3 h is accepted; it must be rejected"})
    to_gate(m, run, "P7")
    m.resume(run, {"action": "work_ticket", "item": "CR-001"})
    m.wait(run)
    states = [h.state for h in ArtefactStore(root).load().changes["CR-001"].history]
    assert states[1] == "reproduced", "the regression test ran on its own and failed"


@pytest.mark.req("ENV-42")
def test_when_a_regression_test_cannot_run_its_error_is_shown(tmp_path, monkeypatch):
    broken = dict(REPRODUCE_3H, imports=["from app.nowhere import Nothing"])
    m, run, view, _ = buggy_deployed(tmp_path, monkeypatch, regression=broken)
    m.resume(run, {"action": "open_ticket", "fields": {"kind": "bug"}, "feedback": "Bookings are wrong"})
    to_gate(m, run, "P7")
    m.resume(run, {"action": "work_ticket", "item": "CR-001"})
    view = to_gate(m, run, "P7")
    note = view.gate["tickets"][0]["history"][-1]["note"]
    assert "did not run" in note and "app.nowhere" in note, "the developer sees why"


@pytest.mark.req("ENV-60", "ENV-11")
def test_a_change_set_asks_its_open_questions_first(tmp_path):
    asking = {**GROUPS_3H, "questions": [{"question": "How many students may a group have?", "why": "a limit",
                                          "options": ["3", "5"], "assumption_if_unanswered": "3"}]}
    m, run, view, t = deployed(tmp_path, **{"requirements.assess": [asking, GROUPS_3H]})
    m.resume(run, {"action": "open_ticket", "fields": {"kind": "requirement"}, "feedback": "Groups book rooms"})
    to_gate(m, run, "P7")
    m.resume(run, {"action": "work_ticket", "item": "CR-001"})
    view = to_gate(m, run, "P1.questions")
    assert view.gate["questions"][0]["question"] == "How many students may a group have?"
    m.resume(run, {"action": "answer", "answers": ["5"]})
    to_gate(m, run, "P1")
    second = [c for c in t.calls if c["prompt"] == "requirements.assess"][-1]["messages"][1]["content"]
    assert "How many students may a group have? → 5" in second, "the answer goes into the assessment"


@pytest.mark.req("ENV-60", "ENV-62", "C2")
def test_a_fundamental_change_rebuilds_the_affected_views_and_keeps_ids(tmp_path):
    fundamental = {**GROUPS_3H, "fundamental": True, "reason": "single bookings become group bookings"}
    m, run, view, t = deployed(tmp_path, **{"requirements.assess": [fundamental]})
    root = view.values["project_root"]
    before = ArtefactStore(root).load()
    m.resume(run, {"action": "open_ticket", "fields": {"kind": "requirement"}, "feedback": "Groups book rooms"})
    to_gate(m, run, "P7")
    with using(WORKING_SERVICE):
        m.resume(run, {"action": "work_ticket", "item": "CR-001"})
        to_gate(m, run, "P1")
        calls = len(t.calls)
        m.resume(run, {"action": "approve"})
        view = to_gate(m, run, "P2")
    rebuilt = {c["prompt"] for c in t.calls[calls:] if c["prompt"].startswith("design.")}
    assert {"design.use_cases", "design.classes"} <= rebuilt, "the affected views were rebuilt"
    after = ArtefactStore(root).load()
    assert set(before.classes) <= set(after.classes), "every class that survives keeps its ID"
    ticket = after.changes["CR-001"]
    assert ticket.fundamental and "untouched" in ticket.impact_summary
    assert view.gate["ticket"]["fundamental"] and view.gate["ticket"]["impact_summary"] == ticket.impact_summary
    assert any(i["note"].startswith("CR-001 · rebuilt") for i in view.gate["items"])
    assert any(e["kind"] == "impact" and "fundamental" in e["msg"] for e in m.events(run))


@pytest.mark.req("ENV-20", "ENV-22", "C3")
def test_approve_with_an_open_finding_asks_the_design_agent_once_and_says_what_still_blocks(tmp_path):
    """Live run 2026-12-02: "approve" with an open finding approved nothing and logged "Approved every diagram",
    so the headless run approved 20 times in a row. Now the DesignAgent gets one try at the view where the finding
    is fixed, and the log names what still blocks; a second approve does not ask again."""
    m, run, view, t = deployed(tmp_path, **{"requirements.assess": [GROUPS_3H]})
    m.resume(run, {"action": "open_ticket", "fields": {"kind": "requirement"},
                   "feedback": "Groups book rooms together, up to 3 h"})
    to_gate(m, run, "P7")
    with using(WORKING_SERVICE):
        m.resume(run, {"action": "work_ticket", "item": "CR-001"})
        to_gate(m, run, "P1")
        m.resume(run, {"action": "approve"})
        view = to_gate(m, run, "P2")
        assert next(i for i in view.gate["items"] if i["key"] == "use_case")["status"] == "finding"
        asked = len([c for c in t.calls if c["prompt"] == "design.use_cases"])
        m.resume(run, {"action": "approve"})
        view = to_gate(m, run, "P2")
        assert len([c for c in t.calls if c["prompt"] == "design.use_cases"]) == asked + 1, "the agent got one try"
        msgs = [e["msg"] for e in m.events(run)]
        assert any("block approval — asking the DesignAgent" in x for x in msgs)
        assert any(x.startswith("Approved the other diagrams; still blocked: ") for x in msgs)
        m.resume(run, {"action": "approve"})
        to_gate(m, run, "P2")
        assert len([c for c in t.calls if c["prompt"] == "design.use_cases"]) == asked + 1, "no loop on the same finding"


# ---------------------------------------------------------------- ship anyway and tickets in work (ADR 0026)
UNCLEAR_LIST = {"classification": "SPEC_AMBIGUITY", "explanation": "REQ-001 does not say what a list of bookings shows",
                "file": "app/booking_service.py", "fix": ""}


def deployed_during(tmp_path, target: str, break_service: bool):
    """A code ticket on `target` is worked off; on the way REQ-001's test starts failing (the analyst finds the
    requirement unclear, so nothing is repaired) and the developer approves P5 anyway. Since 2026-12-03 the app runs,
    so P6 deploys it; the failing test is a bug ticket from P5 (it no longer blocks P6)."""
    m, run, view, t = deployed(tmp_path, **{"failure.analyse": [UNCLEAR_LIST]})
    root = Path(view.values["project_root"])
    m.resume(run, {"action": "open_ticket", "fields": {"kind": "code", "target": target}, "feedback": "Tidy it up"})
    to_gate(m, run, "P7")
    m.resume(run, {"action": "work_ticket", "item": "CR-001"})
    to_gate(m, run, "P4")
    if break_service:  # a developer edit in the same review breaks list_bookings — not the ticket's file
        svc = root / "03-code" / "app" / "booking_service.py"
        broken = svc.read_text().replace("return list(getattr(self, '_bookings', []))", "return []")
        m.resume(run, {"action": "edit_item", "item": "app/booking_service.py", "fields": {"content": broken}})
        to_gate(m, run, "P4")
    m.resume(run, {"action": "approve"})
    to_gate(m, run, "P5")
    m.resume(run, {"action": "approve"})
    view = to_gate(m, run, "P6")
    assert view.gate["ok"] and not view.gate["repairs"], "the app runs; failing tests are reported, not repaired"
    m.resume(run, {"action": "approve"})
    return m, run, to_gate(m, run, "P7"), root


@pytest.mark.req("ENV-60", "ENV-51")
def test_going_on_with_failing_tests_closes_a_ticket_whose_change_is_unrelated_to_them(tmp_path):
    """A ticket being fixed closed only when a deployment passed; after "ship anyway" it stayed "fixing" forever,
    although its change was deployed. Its own checks pass and the failure is elsewhere: it closes."""
    m, run, view, root = deployed_during(tmp_path, "app/main.py", break_service=True)
    tk = {t["id"]: t for t in view.gate["tickets"]}
    assert tk["CR-001"]["state"] == "closed" and tk["CR-001"]["commit"]
    assert "deployed" in tk["CR-001"]["history"][-1]["note"] and "unrelated" in tk["CR-001"]["history"][-1]["note"]
    bug = next(t for t in tk.values() if t["kind"] == "bug")
    assert bug["source"] == "test_run" and bug["id"] in tk["CR-001"]["history"][-1]["note"]
    assert bug["state"] == "open", "the failure itself stays a ticket"
    assert "CR-001" in view.gate["notice"], "the developer is told what happened to the ticket"


@pytest.mark.req("ENV-60", "ENV-51")
def test_going_on_with_failing_tests_keeps_a_ticket_whose_change_fails_open_and_says_why(tmp_path):
    m, run, view, root = deployed_during(tmp_path, "app/booking_service.py", break_service=False)
    tk = {t["id"]: t for t in view.gate["tickets"]}
    bug = next(t for t in tk.values() if t["kind"] == "bug")
    assert tk["CR-001"]["state"] == "fixing", "its own change is part of the failure: not done"
    note = tk["CR-001"]["history"][-1]["note"]
    assert "deployed" in note and bug["id"] in note, "it names the bug ticket whose fix closes it"
    assert "CR-001" in view.gate["notice"]
