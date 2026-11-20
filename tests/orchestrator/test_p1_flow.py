import subprocess

import pytest

from env.artefacts.store import ArtefactStore
from env.llm.transport import Completion, LLMError
from env.orchestrator.runner import RunManager
from tests.fakes import DRAFT, NO_QUESTIONS, QUESTIONS, scripted_llm

DESC = "An app where HSG students can book study rooms."


def manager(tmp_path, script, transport=None):
    llm, t = scripted_llm(tmp_path, script)
    if transport is not None:
        llm._transport = transport
    return RunManager(tmp_path / "home", llm, phases=("P1",)), t


def to_gate(m, run_id, gate):
    import time
    deadline = time.monotonic() + 120  # a slow CI machine: wait for the run, not a fixed 30 s
    while True:
        m.wait(run_id)
        view = m.view(run_id)
        if view.status != "running" or time.monotonic() > deadline:
            break
    assert view.status == "waiting", view
    assert view.gate["gate"] == gate, view.gate
    return view


@pytest.mark.req("ENV-01", "ENV-02", "ENV-11")
def test_questions_then_requirements_then_approval(tmp_path):
    m, t = manager(tmp_path, {"requirements.clarify": [QUESTIONS, NO_QUESTIONS], "requirements.draft": [DRAFT]})
    run = m.start("Room booking", DESC)

    view = to_gate(m, run, "P1.questions")
    assert [q["question"] for q in view.gate["questions"]][1] == "Until when can a booking be cancelled?"
    m.resume(run, {"action": "answer", "answers": ["2 h", None]})

    view = to_gate(m, run, "P1")
    rows = view.gate["requirements"]
    assert [(r["id"], r["name"]) for r in rows][:2] == [("REQ-001", "Book a room"), ("REQ-002", "Booking lasts at most 2 h")]
    assert view.gate["warnings"]  # hallucinated refs from the scripted draft are shown, not hidden
    assert [c["prompt"] for c in t.calls] == ["requirements.clarify", "requirements.clarify", "requirements.draft"]

    m.resume(run, {"action": "approve"})
    m.wait(run)
    view = m.view(run)
    assert view.status == "done" and view.values["outcome"] == "approved"
    model = ArtefactStore(view.values["project_root"]).load()
    assert {r.status for r in model.requirements.values()} == {"approved"}
    assert model.clarifications["CLR-001"].answer == "2 h"
    log = subprocess.run(["git", "-C", view.values["project_root"], "log", "-1", "--format=%B"],
                         capture_output=True, text=True).stdout
    assert log.startswith("P1: approve") and "REQ-001" in log


@pytest.mark.req("ENV-11")
def test_developer_can_skip_questions_and_accept_assumptions(tmp_path):
    m, t = manager(tmp_path, {"requirements.clarify": [QUESTIONS], "requirements.draft": [DRAFT]})
    run = m.start("rb", DESC)
    to_gate(m, run, "P1.questions")
    m.resume(run, {"action": "skip"})
    to_gate(m, run, "P1")
    draft_prompt = t.calls[-1]["messages"][1]["content"]
    assert "(no answer; assume: 2 h)" in draft_prompt


@pytest.mark.req("ENV-03", "ENV-12")
def test_revise_sends_feedback_and_reject_changes_nothing(tmp_path):
    m, t = manager(tmp_path, {"requirements.clarify": [NO_QUESTIONS], "requirements.draft": [DRAFT]})
    run = m.start("rb", DESC)
    to_gate(m, run, "P1")
    m.resume(run, {"action": "revise", "feedback": "Add a requirement for cancelling"})
    to_gate(m, run, "P1")
    assert "Add a requirement for cancelling" in t.calls[-1]["messages"][1]["content"]
    m.resume(run, {"action": "reject"})
    m.wait(run)
    view = m.view(run)
    assert view.values["outcome"] == "rejected"
    assert ArtefactStore(view.values["project_root"]).load().requirements == {}


@pytest.mark.req("ENV-02")
def test_restart_resumes_from_checkpoint(tmp_path):
    """Spike A done-criterion: restart the server, resume works."""
    m1, _ = manager(tmp_path, {"requirements.clarify": [NO_QUESTIONS], "requirements.draft": [DRAFT]})
    run = m1.start("rb", DESC)
    to_gate(m1, run, "P1")
    del m1  # "server stops"

    m2, t2 = manager(tmp_path, {"requirements.clarify": [NO_QUESTIONS], "requirements.draft": [DRAFT]})
    assert [r.run_id for r in m2.list_runs()] == [run]
    view = to_gate(m2, run, "P1")
    assert view.gate["requirements"][0]["id"] == "REQ-001"
    m2.resume(run, {"action": "approve"})
    m2.wait(run)
    assert m2.view(run).values["outcome"] == "approved"
    assert t2.calls == [], "nothing is recomputed after a restart"


class FlakyTransport:
    """Fails the first call, then behaves."""

    def __init__(self, good):
        self.good, self.failed = good, False

    def complete(self, model, messages, temperature, json_mode, reasoning=None):
        if not self.failed:
            self.failed = True
            raise LLMError("LLM provider error 503: overloaded")
        return self.good.complete(model, messages, temperature, json_mode)


@pytest.mark.req("ENV-05")
def test_llm_error_becomes_a_gate_with_retry(tmp_path):
    from tests.fakes import ScriptedTransport
    m, _ = manager(tmp_path, {}, transport=FlakyTransport(
        ScriptedTransport({"requirements.clarify": [NO_QUESTIONS], "requirements.draft": [DRAFT]})))
    run = m.start("rb", DESC)
    view = to_gate(m, run, "error")
    assert view.gate["reason"] == "agent_error" and "503" in view.gate["message"]
    m.resume(run, {"action": "retry"})
    to_gate(m, run, "P1")


@pytest.mark.req("ENV-04")
def test_activity_log_says_what_each_agent_does(tmp_path):
    m, _ = manager(tmp_path, {"requirements.clarify": [NO_QUESTIONS], "requirements.draft": [DRAFT]})
    run = m.start("rb", DESC)
    to_gate(m, run, "P1")
    events = m.events(run)
    assert [e["agent"] for e in events][:3] == ["orchestrator", "RequirementsAgent", "RequirementsAgent"]
    assert any("3 requirement(s)" in e["msg"] for e in events)
    assert all({"ts", "agent", "phase", "msg", "level"} <= e.keys() for e in events)


def _invalid_draft():
    """A draft the agent accepts but the model rejects: a field that is a dangling ID reference."""
    import copy
    bad = copy.deepcopy(DRAFT)
    bad["requirements"][0]["description"] = "REQ-099"
    return bad


@pytest.mark.req("ENV-05", "ENV-12", "NFR-06")
def test_invalid_draft_is_repaired_by_the_agent_before_the_developer_sees_it(tmp_path):
    m, t = manager(tmp_path, {"requirements.clarify": [NO_QUESTIONS],
                              "requirements.draft": [_invalid_draft(), DRAFT]})
    run = m.start("rb", DESC)
    view = to_gate(m, run, "P1")
    assert [c["prompt"] for c in t.calls].count("requirements.draft") == 2
    assert "REQ-099" in t.calls[-1]["messages"][1]["content"]  # the exact problem was fed back
    m.resume(run, {"action": "approve"})
    m.wait(run)
    assert m.view(run).values["outcome"] == "approved", "an approved draft always commits"


@pytest.mark.req("ENV-05", "NFR-06")
def test_draft_that_stays_invalid_stops_at_an_error_gate_not_a_crash(tmp_path):
    m, t = manager(tmp_path, {"requirements.clarify": [NO_QUESTIONS],
                              "requirements.draft": [_invalid_draft(), _invalid_draft(), DRAFT]})
    run = m.start("rb", DESC)
    view = to_gate(m, run, "error")
    assert view.gate["reason"] == "invalid_patch" and "REQ-099" in view.gate["message"]
    calls = len(t.calls)
    m.resume(run, {"action": "revise", "feedback": "Do not put IDs into descriptions"})
    view = to_gate(m, run, "P1")
    assert len(t.calls) == calls + 1, "resuming the error gate re-runs nothing that was already paid for"
    assert "Do not put IDs into descriptions" in t.calls[-1]["messages"][1]["content"]


class FailingTransport:
    """Fails the first `n` calls, then answers from the script."""

    def __init__(self, good, n):
        self.good, self.n, self.calls = good, n, 0

    def complete(self, model, messages, temperature, json_mode, reasoning=None):
        self.calls += 1
        if self.calls <= self.n:
            raise LLMError("LLM provider error 503: overloaded")
        return self.good.complete(model, messages, temperature, json_mode)


@pytest.mark.req("ENV-05", "NFR-06")
def test_every_failed_retry_stops_at_the_gate_again(tmp_path):
    """Review 2026-11-19: the gate was an interrupt inside the work node, so after one "retry" the next
    failure replayed the earlier answer and retried once more without asking."""
    from tests.fakes import ScriptedTransport
    t = FailingTransport(ScriptedTransport({"requirements.clarify": [NO_QUESTIONS], "requirements.draft": [DRAFT]}), 3)
    m, _ = manager(tmp_path, {}, transport=t)
    run = m.start("rb", DESC)
    for attempt in (1, 2, 3):
        view = to_gate(m, run, "error")
        assert t.calls == attempt, "one LLM call per developer decision, never a silent extra one"
        assert "node" not in view.gate
        m.resume(run, {"action": "retry"})
    to_gate(m, run, "P1")


@pytest.mark.req("ENV-04", "ENV-05")
def test_turning_points_are_typed_and_the_history_is_committed_with_the_project(tmp_path):
    """ADR 0015: typed events; the run's history lives in the project folder, not only in .env-home/."""
    import json
    m, _ = manager(tmp_path, {"requirements.clarify": [NO_QUESTIONS], "requirements.draft": [DRAFT]})
    run = m.start("rb", DESC)
    to_gate(m, run, "P1")
    m.resume(run, {"action": "approve"})
    m.wait(run)
    kinds = [e["kind"] for e in m.events(run)]
    assert {"phase_started", "item_approved", "phase_approved"} <= set(kinds) and "activity" in kinds
    root = m.view(run).values["project_root"]
    history = (ArtefactStore(root).root / "history" / "events.jsonl").read_text().splitlines()
    assert json.loads(history[-1])["kind"] in ("item_approved", "phase_approved")
    tracked = subprocess.run(["git", "-C", root, "ls-files", "history"], capture_output=True, text=True).stdout
    assert "history/events.jsonl" in tracked


@pytest.mark.req("ENV-05")
def test_a_crash_of_the_environment_is_logged_with_its_traceback(tmp_path, monkeypatch):
    m, _ = manager(tmp_path, {"requirements.clarify": [NO_QUESTIONS], "requirements.draft": [DRAFT]})
    import env.orchestrator.graph as g
    monkeypatch.setattr(g.ArtefactStore, "commit", lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
    run = m.start("rb", DESC)
    to_gate(m, run, "P1")
    m.resume(run, {"action": "approve"})
    m.wait(run)
    assert m.view(run).status == "error"
    log = (tmp_path / "home" / "server.log").read_text()
    assert "run rb-" in log and "Traceback" in log and "OSError: disk full" in log
