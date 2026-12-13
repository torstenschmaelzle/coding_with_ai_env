"""ADR 0027: a conflict found after an agent's change is reconciled by the agent right away — once — and the
developer reviews the result (before → after) instead of asking for it."""

import pytest

from env.artefacts.store import ArtefactStore
from tests.orchestrator.test_p1_review import REVISED_R2, at_review, items
from tests.orchestrator.test_p1_flow import to_gate

DUPLICATE = {"conflicts": [{"with": "REQ-001", "kind": "duplicate", "reason": "both demand booking a free room"}]}
CONTRADICTION = {"conflicts": [{"with": "REQ-001", "kind": "contradiction", "reason": "R1 books any slot length"}]}
CLEAN = {"conflicts": []}
RECONCILED_R2 = {**REVISED_R2, "description": "Bookings longer than 3 h are rejected; booking itself is REQ-001."}


def change_r2(tmp_path, checks, revisions=(REVISED_R2, RECONCILED_R2)):
    m, t, run, _ = at_review(tmp_path, **{"requirements.check": list(checks),
                                          "requirements.revise": list(revisions)})
    m.resume(run, {"action": "change_item", "item": "REQ-002", "feedback": "The limit is 3 h"})
    return m, t, run, to_gate(m, run, "P1")


def revise_feedback(t) -> list[str]:
    return [c["messages"][1]["content"] for c in t.calls if c["prompt"] == "requirements.revise"]


@pytest.mark.req("ENV-12", "ENV-13")
def test_a_conflict_after_an_agent_change_is_reconciled_without_asking(tmp_path):
    m, t, run, view = change_r2(tmp_path, [DUPLICATE, CLEAN])
    asks = revise_feedback(t)
    assert len(asks) == 2 and "duplicate with REQ-001" in asks[1], "the agent got the conflict to resolve"
    r = ArtefactStore(view.values["project_root"]).load().requirements["REQ-002"]
    assert r.description == RECONCILED_R2["description"]
    assert items(view)["REQ-002"]["status"] == "pending" and view.gate["conflicts"] == {}, "nothing blocks"
    rec = view.gate["reconciled"]["REQ-002"]
    assert rec["kinds"] == ["duplicate"] and rec["with"] == ["REQ-001"] and not rec["left"]
    assert rec["before"]["description"] == REVISED_R2["description"], "the developer sees before → after"
    assert "reconciled" in items(view)["REQ-002"]["note"].lower()
    m.resume(run, {"action": "approve"})
    m.wait(run)
    assert m.view(run).values["outcome"] == "approved"


@pytest.mark.req("NFR-06", "ENV-13")
def test_reconciling_is_tried_once_and_a_contradiction_left_stays_with_the_developer(tmp_path):
    m, t, run, view = change_r2(tmp_path, [CONTRADICTION, CONTRADICTION])
    assert len(revise_feedback(t)) == 2, "one reconcile attempt, never a loop"
    assert items(view)["REQ-002"]["status"] == "conflict"
    assert view.gate["reconciled"]["REQ-002"]["left"] is True


@pytest.mark.req("ENV-13")
def test_a_duplicate_left_after_reconciling_is_a_warning_not_a_block(tmp_path):
    m, _, run, view = change_r2(tmp_path, [DUPLICATE, DUPLICATE])
    assert items(view)["REQ-002"]["status"] == "pending" and view.gate["conflicts"] == {}
    assert "still overlaps" in items(view)["REQ-002"]["note"].lower()


@pytest.mark.req("ENV-12", "ENV-13")
def test_a_reconciled_contradiction_needs_its_own_approval(tmp_path):
    m, _, run, view = change_r2(tmp_path, [CONTRADICTION, CLEAN])
    assert items(view)["REQ-002"]["status"] == "pending"
    m.resume(run, {"action": "approve"})
    view = to_gate(m, run, "P1")
    assert items(view)["REQ-002"]["status"] == "pending", "approve-all skips a side the agent chose"
    assert items(view)["REQ-001"]["status"] == "approved"
    m.resume(run, {"action": "approve_item", "item": "REQ-002"})
    m.wait(run)
    assert m.view(run).values["outcome"] == "approved"


@pytest.mark.req("ENV-12", "ENV-06")
def test_undo_restores_the_requirement_and_its_conflict(tmp_path):
    m, _, run, view = change_r2(tmp_path, [DUPLICATE, CLEAN])
    m.resume(run, {"action": "undo_reconcile", "item": "REQ-002"})
    view = to_gate(m, run, "P1")
    r = ArtefactStore(view.values["project_root"]).load().requirements["REQ-002"]
    assert r.description == REVISED_R2["description"] and [a.id for a in r.acceptance] == ["AC-002", "AC-003"]
    assert items(view)["REQ-002"]["status"] == "conflict", "back to the developer's decision"
    assert "REQ-002" not in (view.gate.get("reconciled") or {})
    m.resume(run, {"action": "accept_conflict", "item": "REQ-002"})
    view = to_gate(m, run, "P1")
    assert view.gate["conflicts"] == {}


@pytest.mark.req("ENV-12")
def test_the_developers_own_edit_is_never_rewritten(tmp_path):
    m, t, run, _ = at_review(tmp_path, **{"requirements.check": [DUPLICATE]})
    m.resume(run, {"action": "edit_item", "item": "REQ-002", "fields": {
        "name": "Booking lasts at most 90 min", "description": "", "kind": "functional", "priority": "must",
        "ac_0": "AC-002", "given_0": "a free room", "when_0": "a student books 2 h", "then_0": "it is rejected"}})
    view = to_gate(m, run, "P1")
    assert revise_feedback(t) == [] and items(view)["REQ-002"]["status"] == "conflict"


@pytest.mark.req("ENV-12", "ENV-13")
def test_the_requirement_card_shows_before_after_and_undo(tmp_path):
    from fastapi.testclient import TestClient
    from env.ui.app import create_app
    m, _, run, _ = change_r2(tmp_path, [DUPLICATE, CLEAN])
    panel = TestClient(create_app(m)).get(f"/runs/{run}/panel").text
    assert "reconciled this on its own" in panel and "Before → after" in panel
    assert REVISED_R2["description"] in panel and RECONCILED_R2["description"] in panel
    assert 'value="undo_reconcile"' in panel


EMPTY_R2 = {**REVISED_R2, "description": "Nothing beyond REQ-001.", "acceptance": []}
REMOVED_R2 = {**REVISED_R2, "remove": "REQ-001 already says everything this one says"}


@pytest.mark.req("ENV-12", "ENV-13")
def test_a_requirement_that_only_repeats_another_is_removed_when_reconciled(tmp_path):
    """Tic-tac-toe run 2026-12-11: told to drop the duplicate part, the agent could only rewrite REQ-014, so it left an
    empty shell with no criteria; P6 then found a requirement nothing could test. Now it may remove it."""
    m, t, run, view = change_r2(tmp_path, [DUPLICATE], revisions=(REVISED_R2, REMOVED_R2))
    assert "remove" in revise_feedback(t)[1], "the ask says the agent may remove it"
    model = ArtefactStore(view.values["project_root"]).load()
    assert "REQ-002" not in model.requirements and "REQ-002" not in items(view)
    assert not [x for x in model.traces if "REQ-002" in (x.source, x.target)]
    assert any("Removed REQ-002" in e["msg"] and "REQ-001 already says" in e["msg"] for e in m.events(run))
    m.resume(run, {"action": "approve"})
    m.wait(run)
    assert m.view(run).values["outcome"] == "approved"


@pytest.mark.req("ENV-12", "NFR-06")
def test_a_requirement_left_without_criteria_goes_back_to_the_agent_once(tmp_path):
    """A requirement nothing can test is caught where it is made (P1), by the agent that can fix it — not at P6."""
    m, t, run, view = change_r2(tmp_path, [CLEAN, CLEAN], revisions=(EMPTY_R2, REVISED_R2))
    asks = revise_feedback(t)
    assert len(asks) == 2 and "acceptance criterion" in asks[1]
    assert ArtefactStore(view.values["project_root"]).load().requirements["REQ-002"].acceptance


@pytest.mark.req("ENV-12", "NFR-06")
def test_a_requirement_still_without_criteria_is_not_approved(tmp_path):
    m, t, run, view = change_r2(tmp_path, [CLEAN, CLEAN], revisions=(EMPTY_R2, EMPTY_R2))
    assert len(revise_feedback(t)) == 2, "asked once, never a loop"
    assert items(view)["REQ-002"]["status"] == "conflict" and "no acceptance criterion" in items(view)["REQ-002"]["note"]
    assert "approve" not in view.gate["options"] or view.gate["conflicts"].get("REQ-002")
