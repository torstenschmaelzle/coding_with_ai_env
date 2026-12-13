"""ADR 0017 acceptance, scripted on Number Guess (the brief of 2026-11-20): a design change keeps the whole
design consistent. "Add a Scoreboard" goes beyond the requirements and becomes a requirement change; "split
GameService into GameService and TurnLoop" fits them and becomes a design change set — the other views are
updated, marked, reviewed one by one, and the consistency pass has nothing open at the end."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from env.artefacts.store import ArtefactStore
from env.consistency.rules import accepted_keys, check
from env.llm.client import LLMClient
from env.llm.config import LLMConfig
from env.orchestrator.runner import RunManager
from env.ui.app import create_app
from tests.fakes_guess import SINGLE, SPLIT_FULL, GuessTransport
from tests.orchestrator.test_p1_flow import to_gate
from tests.orchestrator.test_p2_flow import approve_design, approve_through


def start(tmp_path, phases=("P1", "P2"), **script):
    t = GuessTransport(**script)
    llm = LLMClient(LLMConfig(api_key="x", mode="live", cache_path=tmp_path / "llm.sqlite"), t)
    m = RunManager(tmp_path / "home", llm, deploy_mode="local", phases=phases)
    run = m.start("Number Guess", "A number guessing game for the terminal.")
    approve_through(m, run, ("P1",))
    return m, run, t


def to_last_p2_gate(m, run):
    """Approve view by view until the deployment view is shown (every view generated, still at P2)."""
    for _ in range(10):
        view = to_gate(m, run, "P2")
        if any(i["view"] == "deployment" for i in view.gate["items"]):
            return view
        m.resume(run, {"action": "approve"})
    raise AssertionError("the deployment view never came")


def after_p2(m, run):
    """The design is approved and committed; the developer is at the code gate."""
    approve_design(m, run)
    return to_gate(m, run, "P4")


def item(view, key):
    return next(i for i in view.gate["items"] if i["key"] == key)


def open_findings(root):
    model = ArtefactStore(root).load()
    return check(model, None, accepted_keys(model))




@pytest.mark.req("ENV-22", "ENV-24", "ENV-62", "C2", "C7")
def test_splitting_a_class_updates_the_other_views_as_a_design_change_set(tmp_path):
    m, run, t = start(tmp_path, phases=("P1", "P2", "P4", "P5"), **{"design.all": [SINGLE, SPLIT_FULL]})
    view = after_p2(m, run)
    root = view.values["project_root"]
    m.resume(run, {"action": "approve"})  # the code is approved too; the developer is at the test gate
    to_gate(m, run, "P5")
    calls = len(t.calls)
    m.resume(run, {"action": "change_earlier", "fields": {"target": "class"},
                   "feedback": "split GameService into GameService and TurnLoop"})
    view = to_gate(m, run, "P2")
    asked = [c["prompt"] for c in t.calls[calls:]]
    assert asked.count("design.all") == 1, "the whole design again in one call: every view kept consistent"

    model = ArtefactStore(root).load()
    tl = next(cid for cid, c in model.classes.items() if c.name == "TurnLoop")
    assert tl == "CLS-003" and model.classes["CLS-002"].name == "GameService", "IDs are kept"
    again = next(s for s in model.sequences.values() if s.use_case == "UC-002")
    assert {p.ref for p in again.participants} == {"ACT-001", tl}, "the play-again sequence goes to TurnLoop"
    assert model.classes[tl].component, "the component contains TurnLoop"
    assert len(model.requirements) == 3, "requirements are never edited from a design change"

    ticket = model.changes["CR-001"]
    assert ticket.kind == "design" and ticket.source == "developer" and ticket.state == "fixing"
    assert ticket.marks[tl] == "new" and ticket.marks["CLS-002"] == "changed"
    assert "view(s) changed" in ticket.impact_summary and "untouched" in ticket.impact_summary
    marked = {i["key"]: i["mark"] for i in view.gate["items"] if i["mark"]}
    assert {"class", "sequence:SEQ-002", "component"} <= set(marked), marked
    assert "sequence:SEQ-001" not in marked, "what the change did not reach keeps its approval"
    assert item(view, "sequence:SEQ-001")["status"] == "approved"
    assert all(item(view, k)["status"] == "pending" for k in ("class", "sequence:SEQ-002", "component"))
    assert view.gate["ticket"]["id"] == "CR-001"
    assert not [i for i in view.gate["items"] if i["status"] in ("finding", "conflict")]

    reviewed = []
    while view.status == "waiting" and view.gate["gate"] == "P2":  # reviewed one by one, in view order
        k = next(i["key"] for i in view.gate["items"] if i["status"] != "approved")
        reviewed.append(k)
        m.resume(run, {"action": "approve_item", "item": k})
        m.wait(run)
        view = m.view(run)
    assert reviewed == ["class", "sequence:SEQ-002", "component"], "only the marked diagrams, in dependency order"
    assert not open_findings(root), "Lakeside and coverage: nothing open at the end"
    view = to_gate(m, run, "P4")
    files = {i["key"]: (i["mark"], i["status"]) for i in view.gate["items"] if i["mark"]}
    assert files.get("app/turn_loop.py") == ("new", "pending"), files
    assert "app/game.py" not in files, "what the change did not reach keeps its approval"
    assert files.get("app/main.py") == ("changed", "pending"), "the entry point that used play_again is regenerated"
    assert "TurnLoop().play_again" in (Path(root) / "03-code" / "app" / "main.py").read_text()


@pytest.mark.req("ENV-24", "ENV-62", "C2")
def test_reverting_a_split_undoes_the_whole_design_change_set(tmp_path):
    m, run, t = start(tmp_path, **{"design.all": [SINGLE, SPLIT_FULL]})
    view = to_last_p2_gate(m, run)
    root = view.values["project_root"]
    before = ArtefactStore(root).load()
    m.resume(run, {"action": "change_item", "item": "class",
                   "feedback": "split GameService into GameService and TurnLoop"})
    view = to_gate(m, run, "P2")
    assert view.gate["revertable"] == ["class"], "only the diagram the developer changed offers the revert"
    panel = TestClient(create_app(m)).get(f"/runs/{run}/panel").text
    assert "Revert the whole change" in panel
    m.resume(run, {"action": "revert", "item": "class"})
    view = to_gate(m, run, "P2")
    after = ArtefactStore(root).load()
    assert set(after.classes) == set(before.classes) and not after.changes, "classes, sequences and ticket are back"
    assert after.sequences == before.sequences and after.components == before.components
    assert view.gate["ticket"] is None and not [i for i in view.gate["items"] if i["mark"]]


@pytest.mark.req("ENV-24", "ENV-60", "ENV-62", "C2")
def test_a_p7_design_ticket_without_a_target_is_worked_as_a_design_change_set(tmp_path):
    m, run, t = start(tmp_path, phases=("P1", "P2", "P4", "P5", "P6", "P7"), **{"design.all": [SINGLE, SPLIT_FULL]})
    approve_through(m, run, ("P2", "P4", "P5"))
    view = to_gate(m, run, "P6")
    assert view.gate["ok"], [c for c in view.gate["checks"] if not c["ok"]]
    m.resume(run, {"action": "approve"})
    to_gate(m, run, "P7")
    root = view.values["project_root"]

    m.resume(run, {"action": "open_ticket", "fields": {"kind": "design"},
                   "feedback": "split GameService into GameService and TurnLoop"})
    to_gate(m, run, "P7")
    m.resume(run, {"action": "work_ticket", "item": "CR-001"})
    view = to_gate(m, run, "P2")
    model = ArtefactStore(root).load()
    ticket = model.changes["CR-001"]
    assert ticket.state == "fixing" and "TurnLoop" in {c.name for c in model.classes.values()}
    assert {"class", "sequence:SEQ-002", "component"} <= {i["key"] for i in view.gate["items"] if i["mark"]}
    assert any(k.startswith("03-code/") for k in ticket.marks), "the code that uses the split class is marked"
    assert any(k.startswith("04-tests/") for k in ticket.marks), "and the tests that use it"
    approve_design(m, run)

    view = to_gate(m, run, "P4")
    marks = {i["key"]: i["mark"] for i in view.gate["items"] if i["mark"]}
    assert marks.get("app/turn_loop.py") == "new", marks
    assert "app/game.py" not in marks, "what the change did not reach is not regenerated"
    m.resume(run, {"action": "approve"})
    view = to_gate(m, run, "P5")
    m.resume(run, {"action": "approve"})
    view = to_gate(m, run, "P6")
    assert view.gate["ok"], [c for c in view.gate["checks"] if not c["ok"]]
    m.resume(run, {"action": "approve"})
    to_gate(m, run, "P7")
    ticket = ArtefactStore(root).load().changes["CR-001"]
    assert ticket.state == "closed" and ticket.commit
    assert not open_findings(root)


@pytest.mark.req("ENV-60", "ENV-62", "ENV-02")
def test_a_design_ticket_that_changes_nothing_comes_back_to_the_developer_with_the_reason(tmp_path):
    """Live run 2026-12-03: CR-002 (opened by the FailureAnalyst) changed nothing — the DesignAgent found the design
    consistent — yet the run waited at a P2 gate with nothing marked and the ticket said "fixing". It now goes
    back to the queue, open, with the DesignAgent's reason; the developer closes or rewrites it."""
    m, run, t = start(tmp_path, phases=("P1", "P2", "P4", "P5", "P6", "P7"), **{"design.all": [SINGLE]})
    approve_through(m, run, ("P2", "P4", "P5"))
    view = to_gate(m, run, "P6")
    m.resume(run, {"action": "approve"})
    to_gate(m, run, "P7")
    root = view.values["project_root"]
    m.resume(run, {"action": "open_ticket", "fields": {"kind": "design"}, "feedback": "SEQ-002 contradicts REQ-014"})
    to_gate(m, run, "P7")
    m.resume(run, {"action": "work_ticket", "item": "CR-001"})
    view = to_gate(m, run, "P7")
    ticket = ArtefactStore(root).load().changes["CR-001"]
    assert ticket.state == "open" and "changed nothing" in ticket.history[-1].note
    assert ticket.suggested_kind == "code", "the wrong-kind exit: maybe it is a code change (ADR 0035)"
    assert "CR-001 changed nothing in the design" in view.gate["notice"] and "reject it to close it" in view.gate["notice"]
    assert view.values["phase"] == "P7" and not view.values.get("ticket")


@pytest.mark.req("ENV-02", "ENV-62")
def test_while_a_ticket_is_worked_the_design_gate_shows_no_warnings_from_the_first_design():
    from env.orchestrator.graph import gate_views
    views = [{"view": "classes", "title": "Design classes", "warnings": ["association C1–E1: unknown class, dropped"]}]
    assert gate_views({"design_views": views})[0]["warnings"], "the first design pass shows its warnings"
    assert gate_views({"design_views": views, "ticket": "CR-002"})[0]["warnings"] == [], "a ticket: not its warnings"
    assert views[0]["warnings"], "the stored views keep them"


@pytest.mark.req("ENV-22", "ENV-23", "ENV-24", "C1")
def test_a_change_set_in_the_first_design_does_not_skip_the_refinement(tmp_path):
    """Room booking runs 2026-12-05 (and Jass-Tisch): a consistency finding fixed in P2 opened a design ticket; it
    stayed open after P2, so the run went on as if it were a later change — P3 skipped its critique, and P4 showed
    "Working on CR-001" with only marked files to review. A ticket of the first design is closed with P2."""
    m, run, t = start(tmp_path, phases=("P1", "P2", "P3", "P4"), **{"design.all": [SINGLE, SPLIT_FULL]})
    view = to_last_p2_gate(m, run)
    root = view.values["project_root"]
    m.resume(run, {"action": "change_item", "item": "class",
                   "feedback": "split GameService into GameService and TurnLoop"})
    view = to_gate(m, run, "P2")
    assert view.gate["ticket"]["id"] == "CR-001", "the change set is still one reviewable, revertable change"
    approve_design(m, run, stop_at_p3=True)
    view = to_gate(m, run, "P3")
    assert [c["prompt"] for c in t.calls].count("design.critique") == 1, "the critic reviewed the design"
    assert view.values.get("ticket") is None
    assert ArtefactStore(root).load().changes["CR-001"].state == "closed"
    m.resume(run, {"action": "approve"})
    view = to_gate(m, run, "P4")
    assert view.gate.get("ticket") is None, "P4 is the first code, not work on CR-001"
    assert all(not i.get("mark") for i in view.gate["items"]), "every file is offered for review"
