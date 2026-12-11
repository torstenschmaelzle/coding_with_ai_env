"""Spec D10: the ticket-path driver approves a gate only when nothing on it failed, and never copies a test bed
while a server uses that home."""

import sqlite3
import subprocess
import sys

import pytest

import ticket_paths as tp


@pytest.mark.req("ENV-60")
def test_gate_problems_refuses_failed_import_check():
    gate = {"gate": "P4", "check_ok": False, "check_output": "ModuleNotFoundError: app.x", "drift": [], "stubs": []}
    assert any("import" in p for p in tp.gate_problems(gate))
    gate = {"gate": "P4", "check_ok": True, "drift": ["class BalanceService is in the design, not in the code"],
            "stubs": []}
    assert tp.gate_problems(gate) == ["P4 drift: class BalanceService is in the design, not in the code"]


@pytest.mark.req("ENV-60")
def test_gate_problems_passes_clean_p5():
    assert tp.gate_problems({"gate": "P5", "failures": [], "blocked": []}) == []
    assert tp.gate_problems({"gate": "P5", "failures": [{"label": "TST-001 test_x"}], "blocked": []})
    assert tp.gate_problems({"gate": "P6", "checks": [{"name": "home page loads", "ok": False, "detail": "500",
                                                       "blocking": True}]}) == ["P6 check failed: home page loads (500)"]
    assert tp.gate_problems({"gate": "P2"}) == [] and tp.gate_problems({"gate": "P3"}) == []


@pytest.mark.req("ENV-60")
def test_save_refuses_when_home_in_use(tmp_path):
    home = tmp_path / "home"
    (home / "projects" / "r1").mkdir(parents=True)
    sqlite3.connect(home / "checkpoints.sqlite").close()
    (home / "runs.json").write_text('[{"id": "r1"}]')
    holder = subprocess.Popen([sys.executable, "-c",
                               f"import time; f = open({str(home / 'checkpoints.sqlite')!r}, 'rb'); time.sleep(30)"])
    try:
        import time
        for _ in range(50):
            if tp.home_in_use(home):
                break
            time.sleep(0.1)
        with pytest.raises(SystemExit, match="in use"):
            tp.save(home, tmp_path / "beds", "kaffeekasse-p6")
    finally:
        holder.kill()
    holder.wait()
    tp.save(home, tmp_path / "beds", "kaffeekasse-p6")
    assert (tmp_path / "beds/kaffeekasse-p6/projects/r1").is_dir()
    restored = tmp_path / "home2"
    tp.restore(tmp_path / "beds", "kaffeekasse-p6", restored, guard=False)
    assert (restored / "runs.json").read_text() == '[{"id": "r1"}]'


@pytest.mark.req("ENV-60")
def test_reject_path_drives_the_real_run_manager(tmp_path):
    from tests.orchestrator.test_tickets import deployed
    m, run, view, t = deployed(tmp_path)
    out = tp.drive_path(m, run, {"open": {"kind": "requirement", "text": "Members can pay by card."}, "reject": True})
    assert out["problems"] == [] and out["end"].endswith("rejected")


@pytest.mark.req("ENV-60")
def test_build_and_restore_refuse_a_home_outside_the_test_beds(tmp_path):
    with pytest.raises(SystemExit, match="test beds"):
        tp.guard_home(tmp_path / ".env-home")
    tp.guard_home(tp.BEDS / "_home")


@pytest.mark.req("ENV-60")
def test_gate_problems_refuses_a_p2_conflict_but_leaves_a_finding_to_the_design_agent():
    """Tic-tac-toe 2026-12-11 (attempt 4): the driver stopped on "GameService is in no component". At P2 approve is
    what sends a consistency finding to the DesignAgent for its one fix attempt; a conflict with a requirement is
    the developer's to decide."""
    gate = {"gate": "P2", "items": [{"key": "class", "status": "finding"}, {"key": "use_case", "status": "approved"}]}
    assert tp.gate_problems(gate) == []
    gate["items"].append({"key": "states", "status": "conflict"})
    assert tp.gate_problems(gate) == ["P2 states: conflict"]



class _Gates:
    """A run manager that shows one gate after another and records what the driver answered."""

    def __init__(self, gates, root):
        self.gates, self.root, self.sent, self.notes, self.later = list(gates), str(root), [], [], []

    def wait(self, run, timeout=0):
        pass

    def view(self, run):
        from types import SimpleNamespace
        g = self.gates[0] if self.gates else None
        return SimpleNamespace(status="waiting" if g else "done", gate=g, error=None,
                               values={"project_root": self.root})

    def events(self, run, since=0):
        return self.notes[since:]

    def resume(self, run, reply):
        self.sent.append(reply)
        self.notes, self.later = self.notes + self.later, []  # what the run logs in answer to this reply
        g = self.gates[0]
        if reply.get("action") in g.get("options", []):
            self.gates.pop(0)


@pytest.mark.req("ENV-60")
def test_the_driver_stops_at_a_gate_that_offers_no_approve(tmp_path):
    """Live run 2026-12-11: P5 offered no approve (a drop proposal was open); the driver pressed approve 35 times."""
    m = _Gates([{"gate": "P5", "options": ["revise", "reject"]}], tmp_path)
    out = tp.advance(m, "r")
    assert out["end"] == "stopped at P5" and "no approve" in out["problems"][0] and len(m.sent) == 0


@pytest.mark.req("ENV-60")
def test_the_driver_confirms_a_drop_the_repair_agent_proposed_and_reports_it(tmp_path):
    from env.testing.runner import save_set_aside, set_aside
    (tmp_path / "04-tests").mkdir()
    (tmp_path / "04-tests/test_req_003.py").write_text('@pytest.mark.trace("TST-007")\ndef test_x():\n    pass\n')
    save_set_aside(tmp_path, {"TST-007": {"reason": "asserts the opposite of AC-005", "criterion": "AC-005",
                                          "name": "test_x", "verifies": ["REQ-003"]}})  # as the RepairAgent writes it
    m = _Gates([{"gate": "P5", "options": ["revise", "drop_set_aside", "keep_test"]},
                {"gate": "P7", "options": ["approve"]}], tmp_path)
    m.resume = (lambda orig: lambda run, reply: (save_set_aside(tmp_path, {}), orig(run, reply)))(m.resume)
    out = tp.advance(m, "r")
    assert m.sent[0] == {"action": "drop_set_aside", "item": "test_req_003.py", "fields": {"test": "TST-007"}}
    assert out["end"] == "P7"
    assert out["decisions"] == ["P5: dropped TST-007 as the RepairAgent proposed (asserts the opposite of AC-005)"]
    assert not set_aside(tmp_path)


@pytest.mark.req("ENV-60")
def test_a_scenario_home_resumes_its_own_run_whatever_its_name(tmp_path):
    import json
    (tmp_path / "runs.json").write_text(json.dumps([{"run_id": "tic-1", "name": "Tic-tac-toe"}]))
    assert tp._run_id(tmp_path, name=None) == "tic-1"


@pytest.mark.req("ENV-60")
def test_the_driver_stops_when_a_drop_decision_changes_nothing(tmp_path):
    """Live run 2026-12-11: the gate refused the decision, the proposal stayed, the driver sent it 40 times."""
    from env.testing.runner import save_set_aside
    save_set_aside(tmp_path, {"TST-007": {"reason": "wrong", "criterion": "AC-005", "verifies": ["REQ-003"]}})
    m = _Gates([{"gate": "P5", "options": ["revise", "drop_set_aside", "keep_test"]}], tmp_path)
    m.resume = lambda run, reply: m.sent.append(reply)
    out = tp.advance(m, "r")
    assert out["end"] == "stopped at P5" and "TST-007" in out["problems"][0] and len(m.sent) == 1


@pytest.mark.req("ENV-60")
def test_gate_problems_refuses_a_p1_requirement_nothing_can_test_or_in_conflict():
    gate = {"gate": "P1", "requirements": [{"id": "REQ-014", "acceptance": []},
                                            {"id": "REQ-011", "acceptance": [{"id": "AC-020"}]}],
            "items": [{"key": "REQ-003", "status": "conflict"}, {"key": "REQ-011", "status": "pending"}]}
    assert tp.gate_problems(gate) == ["P1 REQ-014: no acceptance criterion", "P1 REQ-003: conflict"]


@pytest.mark.req("ENV-60")
def test_a_resumed_scenario_starts_at_the_ticket_named():
    tickets = {"requirement": {}, "design": {}, "code": {}}
    assert list(tp.tickets_from(tickets, "design")) == ["design", "code"]
    assert list(tp.tickets_from(tickets, None)) == ["requirement", "design", "code"]


@pytest.mark.req("ENV-60")
def test_a_scenario_always_asks_the_model(tmp_path):
    """Tic-tac-toe 2026-12-11 (Kaffeekasse 2026-12-06 before it): the "fresh" run used the default `replay` mode and
    took P1–P3 from the cache. The rule "use LLM_MODE=live" lived only in the failure log; the driver now holds it."""
    assert tp.scenario_mode({}) == "record"
    assert tp.scenario_mode({"LLM_MODE": "replay"}) == "record"
    assert tp.scenario_mode({"LLM_MODE": "replay-strict"}) == "record"
    assert tp.scenario_mode({"LLM_MODE": "live"}) == "live"
    assert tp._manager(tmp_path, mode="record").llm.config.mode == "record"


@pytest.mark.req("ENV-60")
def test_the_driver_sends_p2_findings_to_the_design_agent_and_reports_what_is_left(tmp_path):
    gates = _Gates([{"gate": "P2", "options": ["approve"], "items": [{"key": "class", "status": "finding",
                     "findings": [{"rule": "COV-CMP", "message": "GameService is in no component"}]}]}], tmp_path)
    gates.later = [{"agent": "orchestrator", "phase": "P2", "level": "warning",
                    "msg": "Note (COV-CMP): GameService is in no component"}]
    out = tp.advance(gates, "run")
    assert gates.sent == [{"action": "approve"}]
    assert out["decisions"] == [
        "P2: approve sent 1 consistency finding(s) to the DesignAgent (GameService is in no component)",
        "P2: left as a note after its fix attempt: Note (COV-CMP): GameService is in no component"]


@pytest.mark.req("ENV-60")
def test_the_driver_applies_the_refinement_findings(tmp_path):
    """Tic-tac-toe 2026-12-11: the DesignCritic found 8 points and the driver approved the design without applying
    one, so refinement never changed the design. A developer applies them: every finding of a round is ticked, at
    most as many rounds as P3 offers, then the design is approved."""
    p3 = {"gate": "P3", "options": ["apply", "approve", "reject"],
          "findings": [{"key": "F1", "kind": "naming", "why": "unclear name"},
                       {"key": "F2", "kind": "inconsistency", "why": "L2: GameService is in no component"}]}
    gates = _Gates([p3, {"gate": "P2", "options": ["approve"], "items": []}, {**p3, "findings": []}], tmp_path)
    out = tp.advance(gates, "run")
    assert gates.sent == [{"action": "apply", "items": ["F1", "F2"], "feedback": ""}, {"action": "approve"},
                          {"action": "approve"}]
    assert out["decisions"] == ["P3: applied 2 refinement finding(s): F1 naming, F2 inconsistency"]
    many = _Gates([p3] * (tp.P3_ROUNDS + 1), tmp_path)
    tp.advance(many, "run")
    assert [s["action"] for s in many.sent] == ["apply"] * tp.P3_ROUNDS + ["approve"]


@pytest.mark.req("ENV-60")
def test_the_driver_stops_when_the_change_analyst_disagrees_with_the_kind(tmp_path):
    """Tic-tac-toe 2026-12-11: the ChangeAnalyst said the tab-title ticket was a requirement change; the ticket showed
    it, and the driver worked the ticket as a code ticket anyway. A developer reads the objection: the driver stops."""
    p7 = {"gate": "P7", "options": ["open_ticket", "work_ticket", "retriage", "keep_kind"], "tickets": []}
    shown = {**p7, "tickets": [{"id": "CR-006", "kind": "code", "state": "open", "suggested_kind": "requirement",
                                "suggestion": "the tab title is new visible behaviour"}]}
    gates = _Gates([p7, shown], tmp_path)
    out = tp.drive_path(gates, "run", {"open": {"kind": "code", "text": "Show the state in the tab title."}})
    assert [s["action"] for s in gates.sent] == ["open_ticket"], "the ticket is not worked"
    assert out["end"] == "stopped at P7 · CR-006 open"
    assert out["problems"] == ["the ChangeAnalyst thinks CR-006 is a requirement change, not code: "
                               "the tab title is new visible behaviour"]


@pytest.mark.req("ENV-60")
def test_the_driver_reads_the_ticket_file_before_every_ticket(tmp_path):
    """Tic-tac-toe 2026-12-11: the list was read once at P7, so emptying the file did not stop a ticket that had
    not been opened yet."""
    f = tmp_path / "t.json"
    f.write_text('{"requirement": {"open": {}}, "design": {"open": {}}, "code": {"open": {}}}')
    assert tp.next_ticket(f, None, set()) == ("requirement", {"open": {}})
    f.write_text('{"requirement": {"open": {}}}')
    assert tp.next_ticket(f, None, {"requirement"}) is None, "removed from the file: never opened"
    f.write_text('{"requirement": {}, "design": {"open": {}}, "code": {"open": {}}}')
    assert tp.next_ticket(f, "code", set()) == ("code", {"open": {}})


@pytest.mark.req("ENV-60")
def test_the_driver_applies_only_the_refinement_findings_that_matter_for_the_app(tmp_path):
    p3 = {"gate": "P3", "options": ["apply", "approve", "reject"],
          "findings": [{"key": "F1", "kind": "inconsistency", "source": "critic", "affects_app": True},
                       {"key": "F2", "kind": "naming", "source": "critic", "affects_app": False},
                       {"key": "F3", "kind": "inconsistency", "source": "rules"}]}
    gates = _Gates([p3, {"gate": "P2", "options": ["approve"], "items": []},
                    {**p3, "findings": [{"key": "F1", "kind": "naming", "source": "critic", "affects_app": False}]}],
                   tmp_path)
    out = tp.advance(gates, "run")
    assert gates.sent == [{"action": "apply", "items": ["F1", "F3"], "feedback": ""}, {"action": "approve"},
                          {"action": "approve"}], "a round with only diagram notes is approved"
    assert out["decisions"] == ["P3: applied 2 refinement finding(s): F1 inconsistency, F3 inconsistency"]
