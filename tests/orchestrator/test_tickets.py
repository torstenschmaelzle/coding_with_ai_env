"""ADR 0015: maintenance runs on tickets kept in the project model."""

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


@pytest.mark.req("ENV-60", "ENV-61")
def test_a_change_set_changes_business_rules_too(tmp_path):
    """Tic-tac-toe 2026-12-12: BR-009 "no score is kept" contradicted the score ticket; the DesignAgent said so
    twice, and the RequirementsAgent answered "0 changes" because a change set could not name a rule."""
    rules = {"changes": [
        {"action": "modify", "ref": "BR-001", "reason": "the deadline moves",
         "rule": {"name": "Cancel 12 h before", "condition": "start - now >= 12 h"}},
        {"action": "add", "reason": "a new limit", "rule": {"name": "At most 3 bookings", "condition": "count <= 3"}}],
        "questions": [], "fundamental": False, "reason": ""}
    m, run, view, t = deployed(tmp_path, **{"requirements.assess": [rules]})
    m.resume(run, {"action": "open_ticket", "fields": {"kind": "requirement"}, "feedback": "Cancel up to 12 h before"})
    to_gate(m, run, "P7")
    m.resume(run, {"action": "work_ticket", "item": "CR-001"})
    view = to_gate(m, run, "P1")
    model = ArtefactStore(view.values["project_root"]).load()
    assert model.rules["BR-001"].condition == "start - now >= 12 h"
    [new] = [b for b in model.rules.values() if b.name == "At most 3 bookings"]
    marks = model.changes["CR-001"].marks
    assert marks.get("BR-001") == "changed" and "new" in marks.values()
    [call] = [c for c in t.calls if c["prompt"] == "requirements.assess"]
    assert "BR-001 Cancel 24 h before" in call["messages"][1]["content"], "the agent sees the current rules"


@pytest.mark.req("ENV-60", "ENV-61")
def test_a_change_set_that_adds_a_criterion_to_two_requirements_reaches_p1(tmp_path):
    """Kaffeekasse run 2026-12-04 ("coffee with milk"): two modified requirements, each with one new criterion,
    both got the handle $ac_1 — "handle $ac_1 is defined twice" stopped the run."""
    def modify(ref, ac, name):
        return {"action": "modify", "ref": ref, "reason": "milk costs more", "requirement": {
            **{k: v for k, v in REVISED_R2.items() if k != "acceptance"}, "name": name, "acceptance": [
                {"ref": ac, "given": "a member", "when": "a coffee is ticked", "then": "the price is added"},
                {"ref": None, "given": "a member", "when": "a coffee with milk is ticked",
                 "then": "the price plus 0.20 is added"}]}}
    two = {"changes": [modify("REQ-001", "AC-001", "Tick a coffee"), modify("REQ-002", "AC-002", "Tick a coffee with milk")],
           "questions": [], "fundamental": False, "reason": ""}
    m, run, view, t = deployed(tmp_path, **{"requirements.assess": [two]})
    m.resume(run, {"action": "open_ticket", "fields": {"kind": "requirement"}, "feedback": "Coffee with milk"})
    to_gate(m, run, "P7")
    m.resume(run, {"action": "work_ticket", "item": "CR-001"})
    view = to_gate(m, run, "P1")
    model = ArtefactStore(view.values["project_root"]).load()
    ids = [a.id for r in ("REQ-001", "REQ-002") for a in model.requirements[r].acceptance]
    assert len(ids) == 4 and len(set(ids)) == 4, "every new criterion has its own ID"


@pytest.mark.req("ENV-60", "ENV-61")
def test_a_change_set_that_replaces_a_criterion_lets_its_tests_go_of_it(tmp_path):
    """Kaffeekasse run 2026-12-04 ("coffee with milk"): the change set rewrote REQ criteria, the tests still named
    the old one — "TST-108 refers to AC-015, which does not exist" stopped the run."""
    replaced = {"changes": [{"action": "modify", "ref": "REQ-002", "reason": "new rule", "requirement": {
        **{k: v for k, v in REVISED_R2.items() if k != "acceptance"}, "acceptance": [
            {"ref": None, "given": "a free room", "when": "a group books 4 h", "then": "the booking is rejected"}]}}],
        "questions": [], "fundamental": False, "reason": ""}
    m, run, view, t = deployed(tmp_path, **{"requirements.assess": [replaced]})
    root = view.values["project_root"]
    old = [a.id for a in ArtefactStore(root).load().requirements["REQ-002"].acceptance]
    users = [x for x, tc in ArtefactStore(root).load().tests.items() if set(old) & {*tc.verifies, tc.oracle_ref}]
    assert users, "the scripted project has tests on the criteria that go"
    m.resume(run, {"action": "open_ticket", "fields": {"kind": "requirement"}, "feedback": "Groups up to 4 h"})
    to_gate(m, run, "P7")
    m.resume(run, {"action": "work_ticket", "item": "CR-001"})
    to_gate(m, run, "P1")
    model = ArtefactStore(root).load()
    assert not set(old) & {a.id for a in model.requirements["REQ-002"].acceptance}
    for x in users:
        tc = model.tests[x]
        assert not set(old) & {*tc.verifies, tc.oracle_ref}, "the test lets go of the dropped criterion"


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
    assert [c["prompt"] for c in t.calls[calls:]][:2] == ["test.regression", "code.all"]  # its test first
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
                "body": "svc = BookingService()\nwith pytest.raises(ValueError):  # bug check\n"
                        "    svc.book(Room(name='A', capacity=2), datetime(2026, 1, 5, 10), datetime(2026, 1, 5, 12, 20))"}
FIX = {"classification": "CODE_BUG", "explanation": "book() never checks the duration",
       "file": "app/booking_service.py", "fix": "Raise ValueError when end - start is longer than 2 h"}


def buggy_deployed(tmp_path, monkeypatch, regression=REPRODUCE_3H, **script):
    """A project whose BookingService allows 2 h 30 min instead of 2 h: the generated test (a 3 h booking) still
    passes, so it is deployed — the bug only shows when a developer books 2 h 20 min."""
    import copy
    import tests.fakes_code as fc
    buggy = copy.deepcopy(fc.WORKING_SERVICE)
    buggy["methods"][0]["body"] = buggy["methods"][0]["body"].replace("timedelta(hours=2)", "timedelta(hours=2, minutes=30)")
    from tests.orchestrator.test_repair_agent import _unbug  # the RepairAgent puts the 2 h limit back
    m, run, view, t = deployed(tmp_path, service=buggy, **{"test.regression": regression if isinstance(regression, list) else [regression],
                                                            "repair.oneshot": [_unbug],
                                                            **script})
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
    repair = next(c for c in t.calls if c["prompt"] == "repair.oneshot")["messages"][1]["content"]
    assert tid in repair and "DID NOT RAISE" in repair, "the RepairAgent got the failing regression test"
    item = next(i for i in view.gate["items"] if i["key"] == "app/booking_service.py")
    assert item["status"] == "pending" and "CR-001" in item["note"]

    view = forward(m, run)
    ticket = ArtefactStore(root).load().changes["CR-001"]
    assert ticket.state == "closed" and ticket.commit
    assert reg.exists() and tid in ArtefactStore(root).load().tests, "the regression test stays"
    p5 = [e for e in m.events(run) if e["kind"] == "ticket_status"]
    assert any("reproduced" in e["msg"] for e in p5) and any("Closed CR-001" in e["msg"] for e in p5)


def _work_bug(m, run, text="A booking of 2 h 20 min is accepted; it must be rejected"):
    m.resume(run, {"action": "open_ticket", "fields": {"kind": "bug", "target": "REQ-002"}, "feedback": text})
    to_gate(m, run, "P7")
    m.resume(run, {"action": "work_ticket", "item": "CR-001"})




def _code_answers(t, monkeypatch, *answers):
    """The CodeAgent's BookingService, one answer per fix attempt (the last one repeats)."""
    import tests.fakes_code as fc
    todo, orig = list(answers), t.complete

    def complete(model, messages, *a, **k):
        if "[prompt:code.all]" in messages[0]["content"] and "class BookingService" in messages[1]["content"]:
            fc.SERVICE = todo.pop(0) if len(todo) > 1 else todo[0]
        return orig(model, messages, *a, **k)
    monkeypatch.setattr(t, "complete", complete)


def _service(book_body_from, to):
    import copy
    import tests.fakes_code as fc
    s = copy.deepcopy(fc.WORKING_SERVICE)
    s["methods"][0]["body"] = s["methods"][0]["body"].replace(book_body_from, to) if book_body_from else to
    return s


FIX2 = dict(FIX, fix="Raise ValueError when end - start is longer than exactly 2 h (not more)")






@pytest.mark.req("ENV-42", "ENV-60")
def test_when_every_attempt_fails_the_code_goes_back_to_the_deployed_version(tmp_path, monkeypatch):
    from tests.orchestrator.test_p5_flow import shown

    def wrong(minutes):
        return lambda messages: {"summary": "tried", "set_aside": [], "remaining": [], "files": [
            {"path": "03-code/app/booking_service.py", "why": "tried",
             "content": shown(messages, "03-code/app/booking_service.py").replace("minutes=30", f"minutes={minutes}")}]}
    m, run, view, t = buggy_deployed(tmp_path, monkeypatch, **{"repair.oneshot": [wrong(45), wrong(50)]})
    root = Path(view.values["project_root"])
    deployed_code = (root / "03-code" / "app" / "booking_service.py").read_text()
    _work_bug(m, run)
    view = to_gate(m, run, "P7")
    ticket = ArtefactStore(root).load().changes["CR-001"]
    assert ticket.state == "reproduced" and "back to the deployed version" in ticket.history[-1].note
    assert (root / "03-code" / "app" / "booking_service.py").read_text() == deployed_code, "nothing half-fixed stays"


@pytest.mark.req("ENV-42", "ENV-60")
def test_rejecting_an_unfixed_bug_removes_its_regression_test(tmp_path, monkeypatch):
    """Kaffeekasse run 2026-12-04: CR-009 was rejected, its regression test TST-315 (a guessed URL) stayed, and
    blocked P5 of the next ticket — the agents may not change a regression test."""
    from tests.fakes import NO_REPAIR
    m, run, view, t = buggy_deployed(tmp_path, monkeypatch, **{"repair.oneshot": [NO_REPAIR]})  # never fixed
    root = Path(view.values["project_root"])
    _work_bug(m, run)
    to_gate(m, run, "P7")
    tid = ArtefactStore(root).load().changes["CR-001"].regression_test
    assert tid and (root / "04-tests" / "regression" / "test_cr_001.py").exists()
    m.resume(run, {"action": "reject_ticket", "item": "CR-001", "feedback": "superseded"})
    to_gate(m, run, "P7")
    model = ArtefactStore(root).load()
    assert model.changes["CR-001"].state == "rejected"
    assert tid not in model.tests and not (root / "04-tests" / "regression" / "test_cr_001.py").exists()
    assert not [tr for tr in model.traces if tr.source == tid]


@pytest.mark.req("ENV-42")
def test_a_regression_test_gets_the_fixtures_its_body_uses():
    from env.agents.test import regression_file
    src = regression_file("TST-157", "buttons_work", "CR-004", "    r = client.get('/')\n    assert r.status_code < 500", [])
    assert "def test_tst157_buttons_work(client):" in src, "the started app with its database, from the conftest"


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
    # first a wrong-kind exit (ADR 0035): the app already does what the test checks — maybe a requirement change
    assert ticket["state"] == "open" and ticket["suggested_kind"] == "requirement", ticket
    assert "passes on the current code" in ticket["history"][-1]["note"]
    m.resume(run, {"action": "keep_kind", "item": "CR-001"})  # the developer insists it is a bug
    to_gate(m, run, "P7")
    m.resume(run, {"action": "work_ticket", "item": "CR-001"})
    view = to_gate(m, run, "P7")
    [ticket] = view.gate["tickets"]
    assert ticket["state"] == "cannot_reproduce" and "passes on the current code" in ticket["history"][-1]["note"]
    assert not [c for c in t.calls if c["prompt"] == "repair.oneshot"], "no fix is attempted on a guess"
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
    assert rebuilt == {"design.all"}, "the whole design again, in one call (ADR 0035)"
    after = ArtefactStore(root).load()
    assert set(before.classes) <= set(after.classes), "every class that survives keeps its ID"
    ticket = after.changes["CR-001"]
    assert ticket.fundamental and "untouched" in ticket.impact_summary
    assert view.gate["ticket"]["fundamental"] and view.gate["ticket"]["impact_summary"] == ticket.impact_summary
    asks = [c["messages"][1]["content"] for c in t.calls[calls:] if c["prompt"] == "design.all"]
    assert any("Rebuild the design" in a and "Groups book rooms" in a for a in asks), "told what changed"
    assert any(e["kind"] == "impact" and "fundamental" in e["msg"] for e in m.events(run))


@pytest.mark.req("ENV-20", "ENV-22", "C3")
def test_an_open_finding_informs_and_does_not_block_approving_the_design(tmp_path):
    """Live run 2026-12-02: a blocking finding made the headless run approve 20 times in a row. ADR 0035: the
    consistency findings inform the developer; approving the design approves it."""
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
        calls = len(t.calls)
        m.resume(run, {"action": "approve"})
        view = to_gate_any(m, run)
    assert view.gate["gate"] != "P2", "approved although a finding is open"
    tries = [c for c in t.calls[calls:] if c["prompt"] == "design.all"]
    assert len(tries) == 3, "the finding stays: three tries (one rule for every loop, 2026-12-11), then it moves on"
    assert "STILL open" in tries[-1]["messages"][1]["content"], "a later try is told the finding survived"


# ---------------------------------------------------------------- ship anyway and tickets in work (ADR 0026)
UNCLEAR_LIST = {"classification": "SPEC_AMBIGUITY", "explanation": "REQ-001 does not say what a list of bookings shows",
                "file": "app/booking_service.py", "fix": ""}


@pytest.mark.req("ENV-60", "ENV-51", "ENV-41")
def test_a_ticket_whose_work_breaks_a_test_is_neither_deployed_nor_closed_until_every_test_passes(tmp_path):
    """Until 2026-12-03 the developer could approve P5 with failing tests, P6 deployed, and tickets were closed
    "as unrelated". Now a red P5 is a dead end until the test passes again or is removed as wrong (with a reason);
    only then is the change deployed and the ticket closed."""
    m, run, view, t = deployed(tmp_path, **{"failure.analyse": [UNCLEAR_LIST]})
    root = Path(view.values["project_root"])
    m.resume(run, {"action": "open_ticket", "fields": {"kind": "code", "target": "app/main.py"}, "feedback": "Tidy it up"})
    to_gate(m, run, "P7")
    m.resume(run, {"action": "work_ticket", "item": "CR-001"})
    to_gate(m, run, "P4")
    svc = root / "03-code" / "app" / "booking_service.py"  # a developer edit in the same review breaks list_bookings
    broken = svc.read_text().replace("return list(getattr(self, '_bookings', []))", "return []")
    m.resume(run, {"action": "edit_item", "item": "app/booking_service.py", "fields": {"content": broken}})
    to_gate(m, run, "P4")
    m.resume(run, {"action": "approve"})
    view = to_gate(m, run, "P5")
    assert "approve" not in view.gate["options"], "a failing test: P5 is not approvable"
    m.resume(run, {"action": "approve"})  # sent anyway
    view = to_gate(m, run, "P5")
    deployments = sum(e["kind"] == "deployed" for e in m.events(run))
    assert view.values["phase"] == "P5" and deployments == 1, "only the first deployment, before the ticket"
    cr = ArtefactStore(root).load().changes["CR-001"]
    assert cr.state == "fixing", "not deployed, so not done"
    [failed] = [x["id"] for r in view.gate["rows"] for x in r["tests"] if x["outcome"] == "failed"]
    module = next(r["module"] for r in view.gate["rows"] if any(x["id"] == failed for x in r["tests"]))
    m.resume(run, {"action": "drop_test", "item": module,
                   "fields": {"test": failed, "reason": "listing bookings is dropped from scope"}})
    view = to_gate(m, run, "P5")
    assert "approve" in view.gate["options"]
    m.resume(run, {"action": "approve"})
    view = to_gate(m, run, "P6")
    assert view.gate["ok"]
    m.resume(run, {"action": "approve"})
    view = to_gate(m, run, "P7")
    tk = {x["id"]: x for x in view.gate["tickets"]}
    assert tk["CR-001"]["state"] == "closed" and "deployed and passing" in tk["CR-001"]["history"][-1]["note"]


@pytest.mark.req("ENV-42", "ENV-43")
def test_a_regression_test_that_fails_before_its_bug_check_is_rewritten_not_counted(tmp_path, monkeypatch):
    """Room booking film, CR-002: the test registered with the password "pw" (too short), failed at login and was
    taken as a reproduction; two fix attempts could not make it pass. A failure before the `# bug check` assertion
    reproduces nothing: the TestAgent rewrites the test once with that failure in view."""
    early = dict(REPRODUCE_3H, body="svc = BookingService()\nassert svc is None, 'setup went wrong'\n"
                                    "with pytest.raises(ValueError):  # bug check\n"
                                    "    svc.book(Room(name='A', capacity=2), datetime(2026, 1, 5, 10), "
                                    "datetime(2026, 1, 5, 12, 20))")
    m, run, view, t = buggy_deployed(tmp_path, monkeypatch, regression=[early, REPRODUCE_3H])
    root = Path(view.values["project_root"])
    _work_bug(m, run)
    to_gate(m, run, "P4")
    calls = [c for c in t.calls if c["prompt"] == "test.regression"]
    assert len(calls) == 2, "rewritten once"
    assert "BEFORE the bug check" in calls[1]["messages"][1]["content"] and "setup went wrong" in calls[1]["messages"][1]["content"]
    ticket = ArtefactStore(root).load().changes["CR-001"]
    assert ticket.state == "verified" and "setup went wrong" not in (root / "04-tests/regression/test_cr_001.py").read_text()
    assert len([x for x in ArtefactStore(root).load().tests.values() if x.level == "regression"]) == 1


@pytest.mark.req("ENV-42", "ENV-43")
def test_three_times_failing_before_the_bug_check_goes_back_to_the_developer_without_a_fix(tmp_path, monkeypatch):
    """Up to 3 attempts, like every loop (ADR 0037); a dropped import is told to the next attempt (departure board
    2026-12-12: the agent wrote the dropped http.client import again)."""
    early = dict(REPRODUCE_3H, body="svc = BookingService()\nassert svc is None, 'setup went wrong'\n"
                                    "assert False  # bug check", imports=["import http.client"])
    m, run, view, t = buggy_deployed(tmp_path, monkeypatch, regression=[early, early, early])
    root = Path(view.values["project_root"])
    _work_bug(m, run)
    view = to_gate(m, run, "P7")
    [ticket] = view.gate["tickets"]
    assert ticket["state"] == "cannot_reproduce" and "before its bug check" in ticket["history"][-1]["note"]
    calls = [c for c in t.calls if c["prompt"] == "test.regression"]
    assert len(calls) == 3
    assert "DROPPED" in calls[1]["messages"][1]["content"] and "http.client" in calls[1]["messages"][1]["content"]
    assert not [c for c in t.calls if c["prompt"] == "repair.oneshot"], "no fix on a test that proved nothing"
    assert not (root / "04-tests" / "regression" / "test_cr_001.py").exists()


@pytest.mark.req("ENV-42")
def test_the_regression_suite_keeps_at_most_ten_tests(tmp_path):
    """A new regression test beyond ten lets the oldest ones of closed tickets go (logged); an open ticket's stays."""
    from env.artefacts.model import ChangeRequest, ProjectModel, TestCase
    from env.orchestrator.graph import MAX_REGRESSION_TESTS, regressions_to_drop
    assert MAX_REGRESSION_TESTS == 10
    m = ProjectModel.empty("rb")
    for i in range(1, 13):
        m.changes[f"CR-{i:03d}"] = ChangeRequest(id=f"CR-{i:03d}", name="b", text="b", kind="bug",
                                                 state="open" if i == 1 else "closed", regression_test=f"TST-{i:03d}")
        m.tests[f"TST-{i:03d}"] = TestCase(id=f"TST-{i:03d}", name="r", verifies=[], level="regression")
    drop = regressions_to_drop(m, keep=MAX_REGRESSION_TESTS - 1)  # room for the new one
    assert drop == [("CR-002", "TST-002"), ("CR-003", "TST-003"), ("CR-004", "TST-004")], drop


@pytest.mark.req("ENV-61")
def test_clear_marks_removes_them_with_a_history_note(tmp_path):
    from env.orchestrator import tickets as tk
    store = ArtefactStore(tmp_path)
    store.init("Kaffeekasse")
    cid = tk.open_ticket(store, "design", "Move the money into a BalanceService")
    tk.add_marks(store, cid, {"CLS-001": "suspect", "CLS-002": "changed"})
    tk.clear_marks(store, cid, ["CLS-001"], "the DesignAgent re-checked it: still fits")
    t = store.load().changes[cid]
    assert t.marks == {"CLS-002": "changed"}
    assert t.history[-1].note == "marks cleared: CLS-001 — the DesignAgent re-checked it: still fits"


@pytest.mark.req("ENV-61", "ENV-62")
def test_disputed_mark_is_cleared(tmp_path):
    """Spec D8 (equipment ticket: 4 marks disputed, 9 of 14 test modules rewritten anyway): a suspect design
    element the DesignAgent re-checks and leaves as it is loses its mark, with the reason in the history."""
    m, run, view, t = deployed(tmp_path, **{"requirements.assess": [GROUPS_3H]})
    m.resume(run, {"action": "open_ticket", "fields": {"kind": "requirement"},
                   "feedback": "Groups book rooms together, up to 3 h"})
    to_gate(m, run, "P7")
    m.resume(run, {"action": "work_ticket", "item": "CR-001"})
    view = to_gate(m, run, "P1")
    root = view.values["project_root"]
    m.resume(run, {"action": "approve"})
    view = to_gate(m, run, "P2")
    ticket = ArtefactStore(root).load().changes["CR-001"]
    fits = {i for item in view.gate["items"] if (item.get("note") or "").startswith("re-checked: still fits")
            for i in item["ids"]}
    assert fits, "the scripted DesignAgent leaves the suspect diagrams as they are"
    assert not {k for k, v in ticket.marks.items() if v == "suspect"} & fits, "no longer marked as changed"
    assert ticket.marks.get("REQ-002") == "changed", "the requirement change itself stays"
    assert any(h.note.startswith("marks cleared: ") and "CLS-003" in h.note for h in ticket.history)


# ---------------------------------------------------------------- suggestions and blocked_by (spec D9)
@pytest.mark.req("ENV-60")
def test_smoke_ticket_starts_suggested_and_not_in_queue(tmp_path):
    from env.orchestrator import tickets as tk
    store = ArtefactStore(tmp_path)
    store.init("Kaffeekasse")
    cid = tk.open_ticket(store, "bug", "The home page answered 500 once", source="smoke_test", state="suggested")
    t = store.load().changes[cid]
    assert t.state == "suggested" and t.history[0].state == "suggested"
    assert "suggested" not in tk.OPEN_STATES
    [row] = tk.rows(store)
    assert row["open"] is False and row["suggested"] is True


@pytest.mark.req("ENV-60")
def test_accept_and_dismiss_suggestion(tmp_path):
    from env.orchestrator import tickets as tk
    m, run, view, t = deployed(tmp_path)
    store = ArtefactStore(view.values["project_root"])
    a = tk.open_ticket(store, "requirement", "Show the price", source="design_agent", state="suggested")
    b = tk.open_ticket(store, "requirement", "Add a logo", source="design_agent", state="suggested")
    m.resume(run, {"action": "accept_suggestion", "item": a})
    to_gate(m, run, "P7")
    m.resume(run, {"action": "dismiss_suggestion", "item": b})
    view = to_gate(m, run, "P7")
    model = store.load()
    assert model.changes[a].state == "open" and model.changes[a].history[-1].note == "accepted by the developer"
    assert model.changes[b].state == "rejected" and model.changes[b].history[-1].note == "dismissed by the developer"
    assert {"accept_suggestion", "dismiss_suggestion"} <= set(view.gate["options"])


@pytest.mark.req("ENV-60", "ENV-03")
def test_ui_posts_accept_suggestion(tmp_path):
    from fastapi.testclient import TestClient
    from env.orchestrator import tickets as tk
    from env.ui.app import create_app
    m, run, view, t = deployed(tmp_path)
    store = ArtefactStore(view.values["project_root"])
    cid = tk.open_ticket(store, "requirement", "Show the price", source="design_agent", state="suggested")
    m.resume(run, {"action": "open_ticket", "feedback": ""})  # a no-op round: the gate lists the tickets again
    to_gate(m, run, "P7")
    c = TestClient(create_app(m))
    page = c.get(f"/runs/{run}/panel").text
    assert "Suggested by the system" in page and 'value="accept_suggestion"' in page
    c.post(f"/runs/{run}/resume?checkpoint={m.view(run).checkpoint}", data={"item": cid, "action": "accept_suggestion"})
    to_gate(m, run, "P7")
    assert store.load().changes[cid].state == "open"


@pytest.mark.req("ENV-62", "ENV-60")
def test_code_ticket_waits_for_upstream_design_ticket_and_is_requeued(tmp_path, monkeypatch):
    """ADR 0035: a fix that needs the design first waits (`blocked_by`) and comes back once that change ships."""
    import re
    from tests.fakes_design import FULL
    from tests.orchestrator.test_p3_flow import WITH_CANCEL
    from tests.orchestrator.test_repair_agent import _unbug

    def conflict(messages):
        tid = re.findall(r"TST-\d+", messages[1]["content"])[0]
        return {"summary": "BookingService needs a cancel step first", "files": [], "set_aside": [], "remaining": [
            {"tests": [tid], "kind": "design_conflict", "reason": "BookingService has no cancel_booking operation",
             "elements": ["CLS-003"]}]}

    m, run, view, t = buggy_deployed(tmp_path, monkeypatch, **{"repair.oneshot": [conflict, _unbug],
                                                                "design.all": [FULL, WITH_CANCEL]})
    root = Path(view.values["project_root"])
    _work_bug(m, run)
    view = to_gate(m, run, "P7")
    model = ArtefactStore(root).load()
    bug = model.changes["CR-001"]
    assert bug.blocked_by and model.changes[bug.blocked_by].kind == "design"
    design = bug.blocked_by
    assert model.changes[design].state == "open", "a design ticket the repair needs is not a suggestion"
    with using(WORKING_SERVICE):  # the CodeAgent's regenerated service works, so the design change can ship
        m.resume(run, {"action": "work_ticket", "item": design})
        forward(m, run)
    model = ArtefactStore(root).load()
    assert model.changes[design].state == "closed"
    assert model.changes["CR-001"].state in ("open", "reproduced") and not model.changes["CR-001"].blocked_by



@pytest.mark.req("ENV-40", "ENV-60")
def test_the_page_map_for_a_bug_starts_with_the_pages_its_ticket_names(tmp_path, monkeypatch):
    """Spec D6: the regression test gets the map with the routes named in the ticket first, so a 6000-character
    budget never cuts off the bug's own page (review 2026-12-11)."""
    import env.orchestrator.graph as graph
    asked = []
    monkeypatch.setattr(graph, "page_map", lambda root, entry, first=None: asked.append(first) or "")
    m, run, view, t = buggy_deployed(tmp_path, monkeypatch)
    _work_bug(m, run, "Posting to /bookings with 2 h 20 min on /rooms/1 is accepted; it must be rejected")
    to_gate(m, run, "P4")
    assert ["/bookings", "/rooms/1"] in asked


@pytest.mark.req("ENV-61", "ENV-12")
def test_a_new_requirement_that_only_repeats_another_is_removed_and_the_ticket_says_so(tmp_path):
    from tests.orchestrator.test_p1_reconcile import DUPLICATE, CLEAN
    new = GROUPS_3H["changes"][1]["requirement"]
    m, run, view, t = deployed(tmp_path, **{"requirements.assess": [GROUPS_3H],
                                            "requirements.check": [CLEAN, DUPLICATE],
                                            "requirements.revise": [{**new, "remove": "REQ-001 covers it"}]})
    m.resume(run, {"action": "open_ticket", "fields": {"kind": "requirement"}, "feedback": "Groups book rooms"})
    to_gate(m, run, "P7")
    m.resume(run, {"action": "work_ticket", "item": "CR-001"})
    view = to_gate(m, run, "P1")
    model = ArtefactStore(view.values["project_root"]).load()
    assert "Groups book rooms together" not in [r.name for r in model.requirements.values()]
    marks = model.changes["CR-001"].marks
    assert list(marks.values()).count("removed") == 2 and marks.get("REQ-002") == "changed"


@pytest.mark.req("ENV-60", "ENV-62", "ENV-40")
def test_a_code_ticket_gets_a_test_of_its_request_that_stays_with_the_app(tmp_path):
    """Tic-tac-toe run 2026-12-11: "show whose turn it is in bold" closed with no test of it — P5 tests come from
    requirements and a code ticket has none, so a later change could drop the line and every check would pass."""
    m, run, view, t = deployed(tmp_path)
    m.resume(run, {"action": "open_ticket", "fields": {"kind": "code", "target": "app/booking.py"},
                   "feedback": "cancel() must log the reason"})
    to_gate(m, run, "P7")
    calls = len(t.calls)
    m.resume(run, {"action": "work_ticket", "item": "CR-001"})
    view = to_gate(m, run, "P4")
    asked = [c for c in t.calls[calls:] if c["prompt"] == "test.regression"]
    assert asked and "cancel() must log the reason" in asked[0]["messages"][1]["content"]
    assert [c["prompt"] for c in t.calls[calls:]].index("test.regression") < \
        [c["prompt"] for c in t.calls[calls:]].index("code.all"), "the test is written before the change"
    root = Path(view.values["project_root"])
    ticket = ArtefactStore(root).load().changes["CR-001"]
    assert ticket.regression_test and (root / "04-tests/regression/test_cr_001.py").is_file()
    view = forward(m, run)
    assert view.gate["tickets"][0]["state"] == "closed"
    assert (root / "04-tests/regression/test_cr_001.py").is_file(), "it stays with the app"


@pytest.mark.req("ENV-60", "ENV-62")
def test_an_upstream_ticket_nothing_waits_for_is_closed_when_a_ticket_goes_through(tmp_path):
    """Departure board 2026-12-12: CR-004 was opened when a repair needed a design change; the next round solved it
    without one, and the design ticket stayed open, asking for work nobody needed."""
    from env.orchestrator import tickets as tk
    m, run, view, t = deployed(tmp_path)
    root = Path(view.values["project_root"])
    store = ArtefactStore(root)
    m.resume(run, {"action": "open_ticket", "fields": {"kind": "code", "target": "app/booking.py"},
                   "feedback": "cancel() must log the reason"})
    view = to_gate(m, run, "P7")
    work = view.gate["tickets"][0]["id"]
    up = tk.open_ticket(store, "design", "The repair in P5 needs changes the design does not allow yet", None,
                        source="repair_agent", evidence=f"raised by {work}")
    other = tk.open_ticket(store, "design", "The change of app/booking.py needs a design change", None,
                           source="code_agent")  # raised by a developer's change at a gate: not ours to close
    m.resume(run, {"action": "work_ticket", "item": work})
    to_gate(m, run, "P4")
    forward(m, run)
    changes = ArtefactStore(root).load().changes
    assert changes[work].state == "closed"
    assert changes[up].state == "rejected" and "nothing waits for it" in changes[up].history[-1].note
    assert changes[other].state == "open", "a ticket no closed ticket raised stays open"
