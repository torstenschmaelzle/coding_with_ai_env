"""The Number Guess run of 2026-11-19, scripted (ADR 0016): single player deployed, then the P7 ticket
"make it multiplayer" with no target — assessed, its full impact marked, the affected views rebuilt, and only
the marked items reviewed down to a new deployment."""

import json

import pytest

from env.artefacts.store import ArtefactStore
from env.llm.client import LLMClient
from env.llm.config import LLMConfig
from env.orchestrator.runner import RunManager
from tests.fakes_guess import TICKET, GuessTransport
from tests.orchestrator.test_p1_flow import to_gate
from tests.orchestrator.test_p2_flow import approve_design, approve_through


def marked(view):
    return [(i["key"], i["mark"], i["status"]) for i in view.gate["items"] if i["mark"]]


@pytest.mark.req("ENV-60", "ENV-61", "ENV-62", "C2")
def test_number_guess_becomes_multiplayer_through_a_change_set(tmp_path):
    t = GuessTransport()
    llm = LLMClient(LLMConfig(api_key="x", mode="live", cache_path=tmp_path / "llm.sqlite"), t)
    m = RunManager(tmp_path / "home", llm, deploy_mode="local")
    run = m.start("Number Guess", "A number guessing game for the terminal.")
    approve_through(m, run, ("P1", "P2", "P4", "P5"))
    view = to_gate(m, run, "P6")
    assert view.gate["ok"], [c for c in view.gate["checks"] if not c["ok"]]
    assert any(c["name"].startswith("CLI plays one scripted session") and c["ok"] for c in view.gate["checks"])
    m.resume(run, {"action": "approve"})
    to_gate(m, run, "P7")
    root = view.values["project_root"]
    before = ArtefactStore(root).load()

    m.resume(run, {"action": "open_ticket", "fields": {"kind": "requirement"}, "feedback": TICKET})
    to_gate(m, run, "P7")
    m.resume(run, {"action": "work_ticket", "item": "CR-001"})
    report = {}
    view = to_gate(m, run, "P1")
    report["P1"] = marked(view)
    assert ("REQ-003", "changed", "pending") in report["P1"], "single player → two players"
    assert sum(1 for _, mk, _ in report["P1"] if mk == "new") == 2
    m.resume(run, {"action": "approve"})

    view = to_gate(m, run, "P2")
    ticket = ArtefactStore(root).load().changes["CR-001"]
    report["impact"], report["fundamental"] = ticket.impact_summary, ticket.fundamental
    assert ticket.fundamental and ticket.state == "fixing"
    report["P2"] = marked(view)
    assert {k for k, _, _ in report["P2"]} >= {"use_case", "domain", "class"}
    after = ArtefactStore(root).load()
    assert set(before.classes) <= set(after.classes) and "Player" in {c.name for c in after.classes.values()}
    approve_design(m, run)

    view = to_gate(m, run, "P4")
    report["P4"] = marked(view)
    assert ("app/player.py", "new", "pending") in report["P4"] and all(st == "pending" for _, _, st in report["P4"]), \
        "every file regenerated for the ticket is reviewed again"
    m.resume(run, {"action": "approve"})
    view = to_gate(m, run, "P5")
    report["P5"] = marked(view)
    m.resume(run, {"action": "approve"})
    view = to_gate(m, run, "P6")
    assert view.gate["ok"], [c for c in view.gate["checks"] if not c["ok"]]
    m.resume(run, {"action": "approve"})
    view = to_gate(m, run, "P7")
    ticket = ArtefactStore(root).load().changes["CR-001"]
    assert ticket.state == "closed" and ticket.commit
    report["closed"] = ticket.history[-1].note
    report["marks"] = dict(ticket.marks)
    (tmp_path / "report.json").write_text(json.dumps(report, indent=1))
    print("\nNUMBER-GUESS-REPORT " + json.dumps(report))
