"""Undo a change set (W4 #5): back to the commit before the ticket's first commit, as a new commit."""

import subprocess

import pytest

from env.artefacts.store import ArtefactStore
from env.orchestrator import tickets
from tests.fakes_code import WORKING_SERVICE, using
from tests.orchestrator.test_p1_flow import to_gate
from tests.orchestrator.test_tickets import deployed, forward


def closed_ticket(store: ArtefactStore, text: str) -> str:
    cid = tickets.open_ticket(store, "code", text)
    tickets.set_state(store, cid, "closed", "deployed")
    return cid


def project(tmp_path):
    store = ArtefactStore(tmp_path / "p")
    store.init("Demo")
    (store.root / "app.py").write_text("v1\n")
    store.commit("P6", [], "deployment")
    a = closed_ticket(store, "first change")
    (store.root / "app.py").write_text("v2\n")
    (store.root / "extra.py").write_text("added by the first change\n")
    store.commit("P4", [], "code", ticket=a)
    store.commit("P7", [], "close", ticket=a)
    b = closed_ticket(store, "second change")
    (store.root / "app.py").write_text("v3\n")
    store.commit("P4", [], "code", ticket=b)
    return store, a, b


@pytest.mark.req("ENV-62", "NFR-05")
def test_commits_record_their_ticket(tmp_path):
    store, a, b = project(tmp_path)
    assert [t for _, _, t in store.history()][:3] == [[b], [a], [a]]
    assert store.history()[-1][2] == [], "init and the first deployment belong to no ticket"


@pytest.mark.req("ENV-62", "NFR-05")
def test_a_change_with_later_work_on_top_is_refused_the_latest_is_undone(tmp_path):
    store, a, b = project(tmp_path)
    with pytest.raises(tickets.UndoRefused, match="came after CR-001 and builds on it"):
        tickets.undo(store, a)
    n = len(store.history())
    tickets.undo(store, b)
    assert (store.root / "app.py").read_text() == "v2\n"
    assert len(store.history()) == n + 1, "a new commit; nothing rewritten"
    assert store.load().changes[b].state == "undone" and store.load().changes[a].state == "closed"


@pytest.mark.req("ENV-62", "NFR-05")
def test_undoing_in_reverse_order_goes_back_past_both(tmp_path):
    store, a, b = project(tmp_path)
    tickets.undo(store, b)
    tickets.undo(store, a)  # b's commits and its undo are passed over: their content is gone already
    assert (store.root / "app.py").read_text() == "v1\n"
    assert not (store.root / "extra.py").exists(), "a file the change set added is removed"
    m = store.load()
    assert {m.changes[a].state, m.changes[b].state} == {"undone"}, "tickets stay on record"
    status = subprocess.run(["git", "-C", str(store.root), "status", "--porcelain"], capture_output=True, text=True)
    assert status.stdout == "", "the undo is committed"


@pytest.mark.req("ENV-62")
def test_only_a_closed_ticket_can_be_undone(tmp_path):
    store, a, b = project(tmp_path)
    c = tickets.open_ticket(store, "bug", "still open")
    with pytest.raises(tickets.UndoRefused, match="only a closed ticket"):
        tickets.undo(store, c)


@pytest.mark.req("ENV-60", "ENV-62", "ENV-02")
def test_undo_from_the_ticket_queue_restores_the_code_and_checks_the_deployment_again(tmp_path):
    m, run, view, t = deployed(tmp_path)
    store = ArtefactStore(view.values["project_root"])
    m.resume(run, {"action": "open_ticket", "fields": {"kind": "code", "target": "app/booking.py"},
                   "feedback": "cancel() must log the reason"})
    to_gate(m, run, "P7")
    m.resume(run, {"action": "work_ticket", "item": "CR-001"})
    with using(WORKING_SERVICE):
        view = forward(m, run)
    assert view.gate["tickets"][0]["state"] == "closed"
    mine = [sha for sha, _, tks in store.history() if "CR-001" in tks]
    assert len(mine) >= 3, "code review, tests, deployment and close were committed for the ticket"
    base = tickets.undo_base(store, "CR-001")

    m.resume(run, {"action": "undo_ticket", "item": "CR-001"})
    to_gate(m, run, "P6")  # the restored version has to prove it runs
    with using(WORKING_SERVICE):
        v = forward(m, run)
    assert v.gate["tickets"][0]["state"] == "undone"
    diff = subprocess.run(["git", "-C", str(store.root), "diff", "--stat", base, "HEAD", "--", "03-code", "04-tests",
                           "05-deploy"], capture_output=True, text=True, check=True).stdout
    assert diff == "", "code, tests and deployment are what they were before the change set"
    import json
    at_base = json.loads(subprocess.run(["git", "-C", str(store.root), "show", f"{base}:model/model.json"],
                                        capture_output=True, text=True, check=True).stdout)
    now = json.loads((store.root / "model/model.json").read_text())
    assert {k: v for k, v in now.items() if k != "changes"} == {k: v for k, v in at_base.items() if k != "changes"}, \
        "the model is the one before the change set; only the ticket records are kept"
    assert "CR-001" not in at_base["changes"] and "CR-001" in now["changes"]
    assert all(sha in [h for h, _, _ in store.history()] for sha in mine), "history kept, nothing rewritten"
    assert any(e["msg"].startswith("Undid CR-001") for e in m.events(run))

    m.resume(run, {"action": "undo_ticket", "item": "CR-001"})
    v = to_gate(m, run, "P7")
    assert "only a closed ticket can be undone" in v.gate["notice"], "a refusal is shown at the gate"
