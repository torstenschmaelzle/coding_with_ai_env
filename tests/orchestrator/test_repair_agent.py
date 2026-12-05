"""ADR 0028: one RepairAgent reads the failing tests and every file, changes code or tests, runs the tests itself and
repeats — instead of an analyst that sees snippets and a fixer that never sees the test. Code still checks it: a test
it removes comes back, a test it sets aside waits for the developer, a regression test is never rewritten."""

import json
import re
from pathlib import Path

import pytest

from env.llm.client import LLMClient
from env.llm.config import LLMConfig
from env.llm.transport import Completion
from env.orchestrator.runner import RunManager
from env.testing.runner import set_aside
from tests.fakes import DRAFT, NO_QUESTIONS
from tests.fakes_code import CodeAwareTransport
from tests.fakes_design import ALL
from tests.orchestrator.test_p1_flow import to_gate
from tests.orchestrator.test_p2_flow import approve_through

SERVICE = "03-code/app/booking_service.py"


def call(name, n=1, **args):
    return {"id": f"c{n}", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}


def tools_round(*calls):
    return Completion("", 50, 10, tool_calls=list(calls))


def answer(summary="list_bookings raised NotImplementedError; it now returns the stored bookings", **extra):
    return Completion(json.dumps({"summary": summary, "changed": [{"file": SERVICE, "why": "implemented"}],
                                  "remaining": [], **extra}), 50, 10)


class AgentTransport:
    """The scripted environment, plus a RepairAgent that works in tool rounds (`steps`, one per call)."""
    supports_tools = True

    def __init__(self, base: CodeAwareTransport, steps: list):
        self.base, self.steps, self.calls = base, list(steps), base.calls

    def complete(self, model, messages, temperature, json_mode, reasoning=None, tools=None):
        if "[prompt:repair.session]" in messages[0]["content"]:
            self.calls.append({"prompt": "repair.session", "messages": [dict(m) for m in messages], "tools": tools,
                               "reasoning": reasoning})
            step = self.steps.pop(0)
            return step(messages) if callable(step) else step
        return self.base.complete(model, messages, temperature, json_mode, reasoning)


def fixed_service(messages) -> Completion:
    """Read what the agent read (the tool result), and write the file with list_bookings implemented."""
    source = next(m["content"] for m in reversed(messages) if m["role"] == "tool" and "booking_service" in m["content"]
                  or m["role"] == "tool" and "class BookingService" in m["content"])
    code = "\n".join(re.sub(r"^\s*\d+ ", "", line, count=1) for line in source.splitlines())
    code = re.sub(r"(def list_bookings\(self[^\n]*\n(?:\s+\"\"\"[^\n]*\"\"\"\n)?)(\s+)raise NotImplementedError[^\n]*",
                  r"\1\2return list(getattr(self, '_bookings', []))", code)
    return tools_round(call("write_file", 2, path=SERVICE, content=code + "\n"))


def p5_with_agent(tmp_path, monkeypatch, steps):
    monkeypatch.setenv("ENV_TOOLS", "inprocess")
    base = CodeAwareTransport({"requirements.clarify": [NO_QUESTIONS], "requirements.draft": [DRAFT], **ALL})
    t = AgentTransport(base, steps)
    llm = LLMClient(LLMConfig(api_key="x", mode="live", cache_path=tmp_path / "llm.sqlite"), t)
    m = RunManager(tmp_path / "home", llm, deploy_mode="local", repair="agent")
    run = m.start("Room booking", "Students book rooms.")
    approve_through(m, run, ("P1", "P2"))
    to_gate(m, run, "P4")
    m.resume(run, {"action": "approve"})  # the default fixture code: list_bookings is a stub, REQ-001's test fails
    return m, run, to_gate(m, run, "P5"), t


FIX = [tools_round(call("run_tests")), tools_round(call("read_file", path=SERVICE)), fixed_service,
       tools_round(call("run_tests", 3)), answer()]


@pytest.mark.req("ENV-42", "ENV-41", "NFR-06")
def test_one_agent_reads_fixes_and_runs_the_tests_itself(tmp_path, monkeypatch):
    m, run, view, t = p5_with_agent(tmp_path, monkeypatch, FIX)
    g = view.gate
    assert g["counts"] == {"passed": 2} and g["repair"]["rounds"] == 1 and g["repair"]["stopped"] is None
    entry = g["repair"]["entries"][0]
    assert entry["agent"] and entry["changed"] == [SERVICE] and "NotImplementedError" in entry["summary"]
    sessions = [c for c in t.calls if c["prompt"] == "repair.session"]
    first = sessions[0]
    names = {s["function"]["name"] for s in first["tools"]}
    assert {"read_file", "write_file", "run_tests", "set_aside_test"} <= names, "it may read, change and run"
    user = first["messages"][1]["content"]
    assert "NotImplementedError" in user and "AC-001" in user, "it sees the failure and the oracle"
    assert first["reasoning"] == "high", "the repair thinks harder than the other agents (ADR 0028)"
    tool_results = [m["content"] for m in sessions[-1]["messages"] if m["role"] == "tool"]
    assert any("2 passed" in r for r in tool_results), "it saw its own fix pass before it answered"
    item = next(i for i in g["items"] if i["key"] == SERVICE)
    assert item["status"] == "pending" and "repaired in P5" in item["note"], "every change is still reviewed"
    assert "What the RepairAgent did" in _panel(m, run)


def _panel(m, run):
    from fastapi.testclient import TestClient
    from env.ui.app import create_app
    return TestClient(create_app(m)).get(f"/runs/{run}/panel").text


@pytest.mark.req("ENV-42", "NFR-06")
def test_a_test_the_agent_deletes_without_a_proposal_comes_back(tmp_path, monkeypatch):
    def delete_tests(messages):
        return tools_round(call("write_file", 1, path="04-tests/test_req_001.py", content="# nothing left\n"))
    m, run, view, _ = p5_with_agent(tmp_path, monkeypatch, [delete_tests, answer("removed the failing test")])
    root = Path(view.values["project_root"])
    assert "TST-001" in (root / "04-tests/test_req_001.py").read_text(), "restored from the snapshot"
    assert any("without setting them aside" in e["msg"] for e in m.events(run))
    assert view.gate["counts"].get("failed") == 1, "the failure is still there for the developer"


@pytest.mark.req("ENV-42", "ENV-13")
def test_a_design_conflict_the_agent_reports_becomes_a_ticket(tmp_path, monkeypatch):
    conflict = Completion(json.dumps({"summary": "the views disagree", "changed": [], "remaining": [
        {"tests": ["TST-001"], "kind": "design_conflict", "reason": "class diagram and sequence disagree on "
         "list_bookings", "elements": []}]}), 50, 10)
    m, run, view, _ = p5_with_agent(tmp_path, monkeypatch, [conflict])
    entry = view.gate["repair"]["entries"][0]
    assert entry["design_tickets"] and entry["groups"][0]["needs_developer"]
    assert "only failures the agents may not change" in view.gate["repair"]["stopped"]


@pytest.mark.req("NFR-06")
def test_a_failed_session_stops_the_repair_and_hands_back(tmp_path, monkeypatch):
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


# ---------------------------------------------------------------- P7: a reproduced bug (ADR 0015 + 0028)
def _unbug(messages) -> Completion:
    source = next(m["content"] for m in reversed(messages) if m["role"] == "tool" and "minutes=30" in m["content"])
    code = "\n".join(re.sub(r"^\s*\d+ ", "", line, count=1) for line in source.splitlines())
    return tools_round(call("write_file", 3, path=SERVICE, content=code.replace(", minutes=30", "") + "\n"))


@pytest.mark.req("ENV-42", "ENV-43", "ENV-60")
def test_a_bug_is_fixed_by_the_agent_and_its_regression_test_is_never_rewritten(tmp_path, monkeypatch):
    import copy
    import tests.fakes_code as fc
    from env.artefacts.store import ArtefactStore
    from tests.fakes_code import using
    from tests.orchestrator.test_p1_review import REVISED_R2
    from tests.orchestrator.test_tickets import REPRODUCE_3H
    monkeypatch.setenv("ENV_TOOLS", "inprocess")
    buggy = copy.deepcopy(fc.WORKING_SERVICE)
    buggy["methods"][0]["body"] = buggy["methods"][0]["body"].replace("timedelta(hours=2)",
                                                                      "timedelta(hours=2, minutes=30)")
    cheat = tools_round(call("write_file", 1, path="04-tests/regression/test_cr_001.py",
                             content="def test_nothing():\n    assert True\n"))
    steps = [cheat, tools_round(call("read_file", 2, path=SERVICE)), _unbug, tools_round(call("run_tests", 4)),
             answer("book() allowed 2 h 30 min; the limit is 2 h again")]
    base = CodeAwareTransport({"requirements.clarify": [NO_QUESTIONS], "requirements.draft": [DRAFT],
                               "requirements.revise": [REVISED_R2], "requirements.check": [{"conflicts": []}],
                               "test.regression": [REPRODUCE_3H], **ALL})
    llm = LLMClient(LLMConfig(api_key="x", mode="live", cache_path=tmp_path / "llm.sqlite"), AgentTransport(base, steps))
    m = RunManager(tmp_path / "home", llm, deploy_mode="local", repair="agent")
    run = m.start("Room booking", "Students book rooms.")
    with using(buggy):
        approve_through(m, run, ("P1", "P2", "P4", "P5", "P6"))
    view = to_gate(m, run, "P7")
    root = Path(view.values["project_root"])
    m.resume(run, {"action": "open_ticket", "fields": {"kind": "bug", "target": "REQ-002"},
                   "feedback": "A booking of 2 h 20 min is accepted; it must be rejected"})
    to_gate(m, run, "P7")
    m.resume(run, {"action": "work_ticket", "item": "CR-001"})
    view = to_gate(m, run, "P4")
    ticket = ArtefactStore(root).load().changes["CR-001"]
    assert ticket.state == "verified", [h.note for h in ticket.history]
    assert "minutes=30" not in (root / SERVICE).read_text(), "fixed by the agent"
    assert "pytest.raises(ValueError)" in (root / "04-tests/regression/test_cr_001.py").read_text(), \
        "the regression test is the bug's definition: the agent's rewrite was put back"
    assert any("regression test of the bug" in e["msg"] for e in m.events(run))
    assert next(i for i in view.gate["items"] if i["key"] == "app/booking_service.py")["status"] == "pending"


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


@pytest.mark.req("ENV-42", "ENV-60")
def test_a_regression_test_the_agent_calls_wrong_is_corrected_once_then_the_bug_is_fixed(tmp_path, monkeypatch):
    """The RepairAgent may not change the bug's regression test; when it is wrong it says so, the TestAgent corrects
    it once (still without the code), it must fail again, and the agent fixes the bug."""
    import copy
    import tests.fakes_code as fc
    from env.artefacts.store import ArtefactStore
    from tests.fakes_code import using
    from tests.orchestrator.test_p1_review import REVISED_R2
    from tests.orchestrator.test_tickets import REPRODUCE_3H
    monkeypatch.setenv("ENV_TOOLS", "inprocess")
    buggy = copy.deepcopy(fc.WORKING_SERVICE)
    buggy["methods"][0]["body"] = buggy["methods"][0]["body"].replace("timedelta(hours=2)",
                                                                      "timedelta(hours=2, minutes=30)")
    wrong_test = dict(REPRODUCE_3H, body="svc = BookingService()\nassert svc is None, 'set up wrong'")

    def flag(messages):
        tid = re.search(r"The regression test (TST-\d+)", messages[1]["content"]).group(1)
        return Completion(json.dumps({"summary": "the regression test is wrong", "changed": [], "remaining": [
            {"tests": [tid], "kind": "wrong_regression_test", "reason": "it asserts the service is None; no "
             "requirement says so", "elements": []}]}), 50, 10)

    def corrected(messages):
        tid = re.search(r'trace\("(TST-\d+)"\)', messages[1]["content"]).group(1)
        return {"imports": [], "tests": [{"id": tid, "body": REPRODUCE_3H["body"]}]}
    steps = [flag, tools_round(call("read_file", 2, path=SERVICE)), _unbug, tools_round(call("run_tests", 4)),
             answer("book() allowed 2 h 30 min; the limit is 2 h again")]
    base = CodeAwareTransport({"requirements.clarify": [NO_QUESTIONS], "requirements.draft": [DRAFT],
                               "requirements.revise": [REVISED_R2], "requirements.check": [{"conflicts": []}],
                               "test.regression": [wrong_test], "test.fix": [corrected], **ALL})
    llm = LLMClient(LLMConfig(api_key="x", mode="live", cache_path=tmp_path / "llm.sqlite"), AgentTransport(base, steps))
    m = RunManager(tmp_path / "home", llm, deploy_mode="local", repair="agent")
    run = m.start("Room booking", "Students book rooms.")
    with using(buggy):
        approve_through(m, run, ("P1", "P2", "P4", "P5", "P6"))
    view = to_gate(m, run, "P7")
    root = Path(view.values["project_root"])
    m.resume(run, {"action": "open_ticket", "fields": {"kind": "bug", "target": "REQ-002"},
                   "feedback": "A booking of 2 h 20 min is accepted; it must be rejected"})
    to_gate(m, run, "P7")
    m.resume(run, {"action": "work_ticket", "item": "CR-001"})
    to_gate(m, run, "P4")
    ticket = ArtefactStore(root).load().changes["CR-001"]
    notes = [h.note for h in ticket.history]
    assert any(n.startswith("regression test corrected") for n in notes), notes
    assert ticket.state == "verified"
    reg = (root / "04-tests/regression/test_cr_001.py").read_text()
    assert "pytest.raises(ValueError)" in reg and "assert svc is None" not in reg
    assert "minutes=30" not in (root / SERVICE).read_text(), "then fixed"
