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
    return RunManager(tmp_path / "home", llm), t


def to_gate(m, run_id, gate):
    m.wait(run_id)
    view = m.view(run_id)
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

    def complete(self, model, messages, temperature, json_mode):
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
