"""ADR 0028 / ADR 0035: one RepairAgent sees every failure and every file and answers in ONE call with the files
it changes. Code still checks it: a test it removes comes back, a test it sets aside waits for the developer, a
regression test is never rewritten, a design conflict becomes a ticket."""

import re
from pathlib import Path

import pytest

from env.llm.client import LLMClient
from env.llm.config import LLMConfig
from env.orchestrator.runner import RunManager
from env.testing.runner import set_aside
from tests.fakes import DRAFT, NO_QUESTIONS
from tests.fakes_code import CodeAwareTransport
from tests.fakes_design import ALL
from tests.orchestrator.test_p1_flow import to_gate
from tests.orchestrator.test_p2_flow import approve_through
from tests.orchestrator.test_p5_flow import shown

SERVICE = "03-code/app/booking_service.py"


def answer(summary="list_bookings raised NotImplementedError; it now returns the stored bookings", files=(),
           **extra):
    return {"summary": summary, "files": list(files), "set_aside": [], "remaining": [], **extra}


def fixed_service(messages) -> dict:
    """The file as the prompt shows it, with list_bookings implemented."""
    code = re.sub(r"(def list_bookings\(self[^\n]*\n(?:\s+\"\"\"[^\n]*\"\"\"\n)?)(\s+)raise NotImplementedError[^\n]*",
                  r"\1\2return list(getattr(self, '_bookings', []))", shown(messages, SERVICE))
    return answer(files=[{"path": SERVICE, "content": code, "why": "implemented"}])


def p5_with_agent(tmp_path, monkeypatch, steps):
    t = CodeAwareTransport({"requirements.clarify": [NO_QUESTIONS], "requirements.draft": [DRAFT],
                            "repair.oneshot": list(steps), **ALL})
    llm = LLMClient(LLMConfig(api_key="x", mode="live", cache_path=tmp_path / "llm.sqlite"), t)
    m = RunManager(tmp_path / "home", llm, deploy_mode="local")
    run = m.start("Room booking", "Students book rooms.")
    approve_through(m, run, ("P1", "P2"))
    to_gate(m, run, "P4")
    m.resume(run, {"action": "approve"})  # the default fixture code: list_bookings is a stub, REQ-001's test fails
    return m, run, to_gate(m, run, "P5"), t


FIX = [fixed_service]


def _panel(m, run):
    from fastapi.testclient import TestClient
    from env.ui.app import create_app
    return TestClient(create_app(m)).get(f"/runs/{run}/panel").text


@pytest.mark.req("ENV-42", "NFR-06")
def test_a_test_the_agent_deletes_without_a_proposal_comes_back(tmp_path, monkeypatch):
    gone = answer("removed the failing test", files=[{"path": "04-tests/test_req_001.py", "content": "# nothing left\n"}])
    m, run, view, _ = p5_with_agent(tmp_path, monkeypatch, [gone])
    root = Path(view.values["project_root"])
    assert "TST-001" in (root / "04-tests/test_req_001.py").read_text(), "restored from the snapshot"
    assert any("without setting them aside" in e["msg"] for e in m.events(run))
    assert view.gate["counts"].get("failed") == 1, "the failure is still there for the developer"


@pytest.mark.req("ENV-42", "ENV-13")
def test_a_design_conflict_the_agent_reports_becomes_a_ticket(tmp_path, monkeypatch):
    conflict = answer("the views disagree", remaining=[
        {"tests": ["TST-001"], "kind": "design_conflict", "reason": "class diagram and sequence disagree on "
         "list_bookings", "elements": []}])
    m, run, view, _ = p5_with_agent(tmp_path, monkeypatch, [conflict])
    entry = view.gate["repair"]["entries"][0]
    assert entry["design_tickets"] and entry["groups"][0]["needs_developer"]


@pytest.mark.req("NFR-06")
def test_a_failed_repair_call_stops_the_repair_and_hands_back(tmp_path, monkeypatch):
    from env.llm.transport import BudgetExhausted

    def broke(messages):
        raise BudgetExhausted("credit used up")
    m, run, view, _ = p5_with_agent(tmp_path, monkeypatch, [broke])
    assert "budget" in view.gate["repair"]["stopped"]

@pytest.mark.req("ENV-42")
def test_the_developer_decides_a_test_the_agent_set_aside(tmp_path, monkeypatch):
    """The fixture has one test per criterion, so the proposal is written as the tool would after its checks."""
    from env.testing.runner import save_set_aside
    m, run, view, _ = p5_with_agent(tmp_path, monkeypatch, FIX)
    root = Path(view.values["project_root"])
    save_set_aside(root, {"TST-002": {"criterion": "AC-002", "reason": "asserts an exact message", "name": "x",
                                      "verifies": ["REQ-002"]}})
    m.resume(run, {"action": "edit_item", "item": "test_req_002.py",
                   "fields": {"content": (root / "04-tests/test_req_002.py").read_text()}})  # re-runs the tests
    view = to_gate(m, run, "P5")
    assert view.gate["set_aside"] == ["TST-002"] and "approve" not in view.gate["options"]
    assert {"drop_set_aside", "keep_test"} <= set(view.gate["options"])
    row = next(r for r in view.gate["rows"] if r["id"] == "REQ-002")
    # its only test waits (the tool itself never sets the last one aside): not green, shown as untested
    assert row["status"] == "untested" and row["tests"][0]["outcome"] == "set aside"
    assert "proposes to drop" in _panel(m, run)
    m.resume(run, {"action": "keep_test", "item": "test_req_002.py", "fields": {"test": "TST-002"}})
    view = to_gate(m, run, "P5")
    assert view.gate["set_aside"] == [] and not set_aside(root), "kept: it runs again"
    save_set_aside(root, {"TST-002": {"criterion": "AC-002", "reason": "asserts an exact message", "name": "x",
                                      "verifies": ["REQ-002"]}})
    m.resume(run, {"action": "drop_set_aside", "item": "test_req_002.py", "fields": {"test": "TST-002"}})
    view = to_gate(m, run, "P5")
    assert "TST-002" not in (root / "04-tests/test_req_002.py").read_text()
    assert view.gate["dropped"][0]["id"] == "TST-002" and "confirmed by the developer" in view.gate["dropped"][0]["reason"]
    assert not set_aside(root)


@pytest.mark.req("ENV-42")
def test_the_drop_and_keep_buttons_work_through_the_web_ui(tmp_path, monkeypatch):
    """Live run 2026-12-05: the buttons reached the run without the test ID ("That test is not set aside")."""
    from fastapi.testclient import TestClient
    from env.testing.runner import save_set_aside
    from env.ui.app import create_app
    m, run, view, _ = p5_with_agent(tmp_path, monkeypatch, FIX)
    root = Path(view.values["project_root"])
    save_set_aside(root, {"TST-002": {"criterion": "AC-002", "reason": "asserts an exact message", "name": "x",
                                      "verifies": ["REQ-002"]}})
    m.resume(run, {"action": "edit_item", "item": "test_req_002.py",
                   "fields": {"content": (root / "04-tests/test_req_002.py").read_text()}})
    to_gate(m, run, "P5")
    ui = TestClient(create_app(m))
    r = ui.post(f"/runs/{run}/resume", data={"action": "drop_set_aside", "item": "test_req_002.py", "test": "TST-002"})
    assert r.status_code == 200
    view = to_gate(m, run, "P5")
    assert not set_aside(root) and "TST-002" not in (root / "04-tests/test_req_002.py").read_text()


# ---------------------------------------------------------------- P7: a reproduced bug (ADR 0015 + 0035)
def _unbug(messages) -> dict:
    return answer("book() allowed 2 h 30 min; the limit is 2 h again", files=[
        {"path": SERVICE, "content": shown(messages, SERVICE).replace(", minutes=30", ""), "why": "the 2 h rule"}])


def _p7_bug(tmp_path, steps, **script):
    import copy
    import tests.fakes_code as fc
    from tests.fakes_code import using
    from tests.orchestrator.test_p1_review import REVISED_R2
    from tests.orchestrator.test_tickets import REPRODUCE_3H
    buggy = copy.deepcopy(fc.WORKING_SERVICE)
    buggy["methods"][0]["body"] = buggy["methods"][0]["body"].replace("timedelta(hours=2)",
                                                                      "timedelta(hours=2, minutes=30)")
    t = CodeAwareTransport({"requirements.clarify": [NO_QUESTIONS], "requirements.draft": [DRAFT],
                            "requirements.revise": [REVISED_R2], "requirements.check": [{"conflicts": []}],
                            "test.regression": [REPRODUCE_3H], "repair.oneshot": list(steps), **ALL, **script})
    llm = LLMClient(LLMConfig(api_key="x", mode="live", cache_path=tmp_path / "llm.sqlite"), t)
    m = RunManager(tmp_path / "home", llm, deploy_mode="local")
    run = m.start("Room booking", "Students book rooms.")
    with using(buggy):
        approve_through(m, run, ("P1", "P2", "P4", "P5", "P6"))
    view = to_gate(m, run, "P7")
    m.resume(run, {"action": "open_ticket", "fields": {"kind": "bug", "target": "REQ-002"},
                   "feedback": "A booking of 2 h 20 min is accepted; it must be rejected"})
    to_gate(m, run, "P7")
    m.resume(run, {"action": "work_ticket", "item": "CR-001"})
    return m, run, to_gate(m, run, "P4"), Path(view.values["project_root"])


@pytest.mark.req("ENV-42", "ENV-43", "ENV-60")
def test_a_bug_is_fixed_by_the_agent_and_its_regression_test_is_never_rewritten(tmp_path):
    from env.artefacts.store import ArtefactStore

    def cheat(messages):
        a = _unbug(messages)
        a["files"].append({"path": "04-tests/regression/test_cr_001.py", "content": "def test_nothing():\n    assert True\n"})
        return a
    m, run, view, root = _p7_bug(tmp_path, [cheat])
    ticket = ArtefactStore(root).load().changes["CR-001"]
    assert ticket.state == "verified", [h.note for h in ticket.history]
    assert "minutes=30" not in (root / SERVICE).read_text(), "fixed by the agent"
    assert "pytest.raises(ValueError)" in (root / "04-tests/regression/test_cr_001.py").read_text(), \
        "the regression test is the bug's definition: the agent's rewrite was put back"
    assert any("regression test of the bug" in e["msg"] for e in m.events(run))
    assert next(i for i in view.gate["items"] if i["key"] == "app/booking_service.py")["status"] == "pending"


@pytest.mark.req("ENV-42", "ENV-60")
def test_a_regression_test_the_agent_calls_wrong_is_corrected_once_then_the_bug_is_fixed(tmp_path):
    """The RepairAgent may not change the bug's regression test; when it is wrong it says so, the TestAgent corrects
    it once (still without the code), it must fail again, and the agent fixes the bug."""
    from env.artefacts.store import ArtefactStore
    from tests.orchestrator.test_tickets import REPRODUCE_3H
    wrong_test = dict(REPRODUCE_3H, body="svc = BookingService()\nassert svc is None, 'set up wrong'  # bug check")

    def flag(messages):
        tid = re.search(r"The regression test (TST-\d+)", messages[1]["content"]).group(1)
        return answer("the regression test is wrong", remaining=[
            {"tests": [tid], "kind": "wrong_regression_test", "reason": "it asserts the service is None; no "
             "requirement says so", "elements": []}])
    m, run, view, root = _p7_bug(tmp_path, [flag, _unbug], **{"test.regression": [wrong_test, REPRODUCE_3H]})
    ticket = ArtefactStore(root).load().changes["CR-001"]
    notes = [h.note for h in ticket.history]
    assert any(n.startswith("regression test corrected") for n in notes), notes
    assert ticket.state == "verified"
    reg = (root / "04-tests/regression/test_cr_001.py").read_text()
    assert "pytest.raises(ValueError)" in reg and "assert svc is None" not in reg
    assert "minutes=30" not in (root / SERVICE).read_text(), "then fixed"


def test_a_regression_test_the_agent_edits_with_a_reason_goes_to_the_test_agent(tmp_path):
    """Room booking film, CR-002: the RepairAgent changed the regression test's too-short password and said why; the
    change was put back and its reason lost, so two right fixes failed. An edit of the regression test, when the
    test still fails, counts as "this test is wrong": the TestAgent corrects it with that reason, then the fix goes on."""
    from env.artefacts.store import ArtefactStore
    from tests.orchestrator.test_tickets import REPRODUCE_3H
    wrong_test = dict(REPRODUCE_3H, body="svc = BookingService()\nassert svc is None, 'set up wrong'  # bug check")
    reg = "04-tests/regression/test_cr_001.py"

    def edit_test(messages):
        return answer("the test set the app up wrongly", files=[
            {"path": reg, "content": shown(messages, reg).replace("assert svc is None", "assert svc is not None"),
             "why": "the setup used a password BR-011 forbids"}])
    m, run, view, root = _p7_bug(tmp_path, [edit_test, _unbug], **{"test.regression": [wrong_test, REPRODUCE_3H]})
    ticket = ArtefactStore(root).load().changes["CR-001"]
    notes = [h.note for h in ticket.history]
    assert any(n.startswith("regression test corrected") and "BR-011" in n for n in notes), notes
    assert ticket.state == "verified" and "minutes=30" not in (root / SERVICE).read_text()


# ---------------------------------------------------------------- predict and verify (spec D2)
def _predicts_but_changes_nothing(messages):
    from tests.orchestrator.test_p5_flow import SERVICE_PATH, shown
    text = messages[1]["content"]
    head = text.split("Failing now", 1)[-1] if "Failing now" in text else text.split("What your change missed", 1)[-1]
    tids = sorted(set(re.findall(r"TST-\d+", head.split("All files", 1)[0].split("Requirements", 1)[0])))
    return {"summary": "looked at it", "set_aside": [], "remaining": [], "files": [
        {"path": SERVICE_PATH, "content": shown(messages, SERVICE_PATH), "why": "no change", "predicts": tids}]}


@pytest.mark.req("ENV-42", "NFR-06")
def test_missed_prediction_gets_one_follow_up(tmp_path, monkeypatch):
    from tests.fakes_code import WORKING_SERVICE
    from tests.orchestrator.test_p5_flow import failing_p5, writes
    m, run, view, t = failing_p5(tmp_path, monkeypatch, **{"repair.oneshot": [_predicts_but_changes_nothing],
                                                            "repair.followup": [writes(WORKING_SERVICE)]})
    entry = view.gate["repair"]["entries"][0]
    assert entry["follow_ups"] == 1 and entry["missed"], "the prediction failed, one follow-up fixed it"
    assert view.gate["counts"] == {"passed": 2} and not view.gate.get("failures")
    follow = next(c for c in t.calls if c["prompt"] == "repair.followup")["messages"][1]["content"]
    assert "predicted to pass" in follow and "TST-" in follow


@pytest.mark.req("ENV-42", "NFR-06")
def test_follow_ups_capped_at_two(tmp_path, monkeypatch):
    from tests.orchestrator.test_p5_flow import failing_p5
    m, run, view, t = failing_p5(tmp_path, monkeypatch, **{"repair.oneshot": [_predicts_but_changes_nothing],
                                                            "repair.followup": [_predicts_but_changes_nothing]})
    entry = view.gate["repair"]["entries"][0]
    assert entry["follow_ups"] == 2
    rounds = len(view.gate["repair"]["entries"])
    assert [c["prompt"] for c in t.calls].count("repair.followup") == 2 * rounds, "two per round, no more"


def _drops_the_failing_test(messages):
    """A follow-up that 'fixes' the miss by deleting the failing test from its module (not setting it aside)."""
    from tests.orchestrator.test_p5_flow import shown
    text = messages[1]["content"]
    tid = re.findall(r"TST-\d+", text.split("What your change missed", 1)[1])[0]
    num = tid.split("-")[1]
    module = next((m for m in re.findall(r"^--- (04-tests/\S+\.py) ---$", text, re.M)
                   if f"def test_tst{num}_" in shown(messages, m)), None)
    if module is None:  # already gone
        return {"summary": "nothing", "set_aside": [], "remaining": [], "files": []}
    src = shown(messages, module)
    start = src.index(f'@pytest.mark.trace("{tid}")')
    nxt = src.find("@pytest.mark.trace(", start + 10)
    return {"summary": "removed a wrong test", "set_aside": [], "remaining": [], "files": [
        {"path": module, "content": src[:start] + (src[nxt:] if nxt > 0 else ""), "why": "wrong test"}]}


@pytest.mark.req("ENV-42", "NFR-06")
def test_a_follow_up_that_deletes_a_failing_test_gets_it_back(tmp_path, monkeypatch):
    """Review 2026-12-11: the guard against dropped tests ran before the follow-ups, so a follow-up could make a red
    test green by deleting it."""
    from tests.orchestrator.test_p5_flow import failing_p5
    m, run, view, t = failing_p5(tmp_path, monkeypatch, **{"repair.oneshot": [_predicts_but_changes_nothing],
                                                            "repair.followup": [_drops_the_failing_test]})
    assert any("without setting them aside" in e["msg"] for e in m.events(run))
    assert view.gate.get("failures"), "the deleted test came back and still fails"


@pytest.mark.req("ENV-42", "ENV-60", "ENV-62")
def test_a_wrong_request_test_of_a_code_ticket_is_written_once_more_in_p5(tmp_path):
    """Departure board CR-006 and tic-tac-toe CR-009 (2026-12-12): a code ticket's locked request test could not
    pass for any correct app (live data; the word "blue" for a colour). The RepairAgent may not change it but says
    it is wrong; the TestAgent writes it once more with that reason, the repair goes on and the ticket closes."""
    from env.artefacts.store import ArtefactStore
    from tests.orchestrator.test_tickets import REPRODUCE_3H, deployed, forward
    wrong = dict(REPRODUCE_3H, body="svc = BookingService()\nassert svc is None, 'checks nothing asked'  # request")
    right = dict(REPRODUCE_3H, body="svc = BookingService()\nassert svc is not None  # request")

    def flag(messages):
        tid = re.search(r"(TST-\d+)[^\n]*CR-001", messages[1]["content"]).group(1)
        return answer("the request test is wrong", remaining=[
            {"tests": [tid], "kind": "wrong_regression_test", "reason": "it asserts the service is None; the "
             "ticket does not ask for that", "elements": []}])
    m, run, view, t = deployed(tmp_path, **{"test.regression": [wrong, right], "repair.oneshot": [flag]})
    root = Path(view.values["project_root"])
    m.resume(run, {"action": "open_ticket", "fields": {"kind": "code", "target": "app/booking.py"},
                   "feedback": "cancel() must log the reason"})
    to_gate(m, run, "P7")
    m.resume(run, {"action": "work_ticket", "item": "CR-001"})
    to_gate(m, run, "P4")
    view = forward(m, run)
    reg = (root / "04-tests/regression/test_cr_001.py").read_text()
    assert "assert svc is not None" in reg and "assert svc is None" not in reg, "written once more"
    assert any("written once more by the TestAgent" in e["msg"] for e in m.events(run))
    assert ArtefactStore(root).load().changes["CR-001"].state == "closed"
