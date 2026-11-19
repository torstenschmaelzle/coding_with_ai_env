"""ADR 0014 in P1: every requirement is its own review item."""

import pytest

from env.artefacts.store import ArtefactStore
from tests.fakes import DRAFT, NO_QUESTIONS
from tests.orchestrator.test_p1_flow import DESC, manager, to_gate

REVISED_R2 = {"name": "Booking lasts at most 3 h", "description": "Longer bookings are rejected.",
              "kind": "functional", "priority": "must", "nfr_category": None,
              "acceptance": [{"ref": "AC-002", "given": "a free room", "when": "a student books 4 h",
                              "then": "the booking is rejected"},
                             {"ref": None, "given": "a free room", "when": "a student books exactly 3 h",
                              "then": "the booking is confirmed"}], "flags": []}
CONFLICT = {"conflicts": [{"with": "REQ-001", "kind": "contradiction", "reason": "R1 books any slot length"},
                          {"with": "REQ-404", "kind": "duplicate", "reason": "hallucinated partner"}]}


def at_review(tmp_path, **script):
    m, t = manager(tmp_path, {"requirements.clarify": [NO_QUESTIONS], "requirements.draft": [DRAFT],
                              "requirements.revise": [REVISED_R2], "requirements.check": [{"conflicts": []}], **script})
    run = m.start("rb", DESC)
    return m, t, run, to_gate(m, run, "P1")


def items(view):
    return {i["key"]: i for i in view.gate["items"]}


@pytest.mark.req("ENV-02", "ENV-12")
def test_each_requirement_is_approved_on_its_own(tmp_path):
    m, _, run, view = at_review(tmp_path)
    assert [i["key"] for i in view.gate["items"]] == ["REQ-001", "REQ-002", "REQ-003", "rules", "glossary"]
    assert {i["status"] for i in view.gate["items"]} == {"pending"}
    root = view.values["project_root"]
    for key in ["REQ-001", "REQ-002", "REQ-003", "rules"]:
        m.resume(run, {"action": "approve_item", "item": key})
        view = to_gate(m, run, "P1")
        assert items(view)[key]["status"] == "approved"
    assert ArtefactStore(root).load().requirements["REQ-001"].status == "approved", "lives in the model"
    m.resume(run, {"action": "approve_item", "item": "glossary"})
    m.wait(run)
    v = m.view(run)
    assert v.status == "done" and v.values["outcome"] == "approved", "the last approval closes the phase"


@pytest.mark.req("ENV-12", "ENV-06")
def test_a_requirement_is_edited_directly_and_keeps_its_ids(tmp_path):
    m, t, run, view = at_review(tmp_path)
    m.resume(run, {"action": "approve_item", "item": "REQ-002"})
    to_gate(m, run, "P1")
    m.resume(run, {"action": "edit_item", "item": "REQ-002", "fields": {
        "name": "Booking lasts at most 90 min", "description": "", "kind": "functional", "priority": "should",
        "ac_0": "AC-002", "given_0": "a free room", "when_0": "a student books 2 h", "then_0": "it is rejected",
        "ac_1": "", "given_1": "", "when_1": "", "then_1": ""}})
    view = to_gate(m, run, "P1")
    r = ArtefactStore(view.values["project_root"]).load().requirements["REQ-002"]
    assert (r.name, r.priority, [a.id for a in r.acceptance]) == ("Booking lasts at most 90 min", "should", ["AC-002"])
    assert r.acceptance[0].when == "a student books 2 h"
    assert items(view)["REQ-002"]["status"] == "pending", "an approved requirement that changed needs approval again"
    assert items(view)["REQ-002"]["note"] == "edited by the developer"
    assert [c["prompt"] for c in t.calls][-1] == "requirements.check", "every change is checked for conflicts"


@pytest.mark.req("ENV-12", "ENV-11")
def test_ask_for_a_change_to_one_requirement(tmp_path):
    m, t, run, view = at_review(tmp_path)
    m.resume(run, {"action": "change_item", "item": "REQ-002", "feedback": "The limit is 3 h"})
    view = to_gate(m, run, "P1")
    revise = next(c for c in t.calls if c["prompt"] == "requirements.revise")["messages"][1]["content"]
    assert "The limit is 3 h" in revise and "REQ-002" in revise and "REQ-001" in revise, "the others are context"
    model = ArtefactStore(view.values["project_root"]).load()
    r = model.requirements["REQ-002"]
    assert r.name == "Booking lasts at most 3 h"
    assert [a.id for a in r.acceptance] == ["AC-002", "AC-003"], "the kept criterion keeps its ID"
    assert model.requirements["REQ-001"].name == "Book a room", "nothing else changes"


@pytest.mark.req("ENV-12", "ENV-13")
def test_a_conflict_blocks_both_requirements_until_resolved(tmp_path):
    m, _, run, view = at_review(tmp_path, **{"requirements.check": [CONFLICT]})
    m.resume(run, {"action": "change_item", "item": "REQ-002", "feedback": "The limit is 3 h"})
    view = to_gate(m, run, "P1")
    assert items(view)["REQ-002"]["status"] == items(view)["REQ-001"]["status"] == "conflict"
    assert view.gate["conflicts"]["REQ-001"][0]["other"] == "REQ-002", "shown on both cards"
    assert all(c["other"] != "REQ-404" for cs in view.gate["conflicts"].values() for c in cs), "unknown IDs dropped"
    m.resume(run, {"action": "approve", })
    view = to_gate(m, run, "P1")
    assert items(view)["REQ-002"]["status"] == "conflict", "approve-all skips what is in conflict"
    m.resume(run, {"action": "accept_conflict", "item": "REQ-001"})
    view = to_gate(m, run, "P1")
    assert items(view)["REQ-001"]["status"] == "pending" and view.gate["conflicts"] == {}
    m.resume(run, {"action": "approve"})
    m.wait(run)
    assert m.view(run).values["outcome"] == "approved"


@pytest.mark.req("ENV-12")
def test_revise_everything_builds_on_the_developers_edits(tmp_path):
    m, t, run, view = at_review(tmp_path)
    m.resume(run, {"action": "edit_item", "item": "REQ-001", "fields": {
        "name": "Book a study room", "kind": "functional", "priority": "must",
        "ac_0": "AC-001", "given_0": "a free room", "when_0": "a student books", "then_0": "confirmed"}})
    to_gate(m, run, "P1")
    m.resume(run, {"action": "revise", "feedback": "Add cancelling"})
    to_gate(m, run, "P1")
    draft = [c for c in t.calls if c["prompt"] == "requirements.draft"][-1]["messages"][1]["content"]
    assert "Book a study room" in draft and "Add cancelling" in draft
