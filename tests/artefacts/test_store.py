import json
import subprocess

import pytest

from env.artefacts.ops import ModelOp, ModelPatch, PatchError
from env.artefacts.store import ArtefactStore, StaleUndo


def git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=True).stdout


def req_patch(name="Booking lasts at most 2 h", handle="$r1"):
    return ModelPatch(agent="RequirementsAgent", phase="P1", summary="requirements", ops=[
        ModelOp(op="add", kind="requirement", id=handle, fields={"name": name, "kind": "functional"}, reason="r")])


@pytest.fixture
def store(tmp_path):
    s = ArtefactStore(tmp_path / "room-booking")
    s.init("room-booking")
    return s


@pytest.mark.req("NFR-05")
def test_init_creates_git_repo_with_empty_model(store):
    assert (store.root / ".git").is_dir()
    assert store.load().meta.name == "room-booking"
    assert "init" in git(store.root, "log", "--format=%s")


def test_preview_does_not_write(store):
    before = store.model_path.read_text()
    preview = store.preview(req_patch())
    assert list(preview.model.requirements) == ["REQ-001"]
    assert preview.findings == []
    assert store.model_path.read_text() == before


@pytest.mark.req("NFR-05")
def test_apply_writes_model_and_patch_log(store):
    applied = store.apply(req_patch())
    assert applied.resolved == {"$r1": "REQ-001"}
    assert list(store.load().requirements) == ["REQ-001"]
    logged = json.loads((store.root / "model/patches/0001-P1-RequirementsAgent.json").read_text())
    assert logged["resolved"] == {"$r1": "REQ-001"} and logged["patch"]["ops"][0]["reason"] == "r"


def test_model_json_is_stable_for_readable_diffs(store):
    store.apply(req_patch())
    text = store.model_path.read_text()
    store.save(store.load())
    assert store.model_path.read_text() == text
    assert text.endswith("\n") and '\n  "meta"' in text


def test_apply_rejects_patch_that_breaks_references(store):
    bad = ModelPatch(agent="DesignAgent", phase="P2", summary="s", ops=[
        ModelOp(op="add", kind="use_case", id="$uc", fields={"name": "Book", "primary_actor": "ACT-009"}, reason="r")])
    with pytest.raises(PatchError, match="ACT-009"):
        store.apply(bad)
    assert store.load().use_cases == {}


@pytest.mark.req("ENV-02")
def test_undo_restores_previous_model(store):
    first = store.apply(req_patch())
    second = store.apply(req_patch(name="Cancel 24 h before", handle="$r2"))
    store.undo(second)
    assert list(store.load().requirements) == ["REQ-001"]
    assert not (store.root / "model/patches/0002-P1-RequirementsAgent.json").exists()
    with pytest.raises(StaleUndo):
        store.undo(second)
    store.undo(first)
    assert store.load().requirements == {}


def test_undo_refuses_when_model_changed_since(store):
    first = store.apply(req_patch())
    store.apply(req_patch(name="other", handle="$r2"))
    with pytest.raises(StaleUndo):
        store.undo(first)


@pytest.mark.req("ENV-02", "ENV-12")
def test_commit_approves_elements_and_records_ids(store):
    store.apply(req_patch())
    sha = store.commit("P1", ["REQ-001"])
    assert store.load().requirements["REQ-001"].status == "approved"
    msg = git(store.root, "log", "-1", "--format=%B")
    assert msg.startswith("P1: approve 1 element(s)")
    assert "Elements: REQ-001" in msg
    assert git(store.root, "rev-parse", "HEAD").strip() == sha
    assert git(store.root, "status", "--porcelain") == ""


@pytest.mark.req("ENV-02")
def test_reset_discards_unapproved_changes(store):
    store.apply(req_patch())
    store.reset()
    assert store.load().requirements == {}
    assert not (store.root / "model/patches").exists() or not any((store.root / "model/patches").iterdir())


@pytest.mark.req("ENV-06", "NFR-05")
def test_committed_ids_are_never_reused_discarded_draft_ids_are(store):
    """Q21: a committed ID is never handed out again; a regenerated draft gets the same IDs as the
    discarded one, so its prompts (and the replay cache) stay identical."""
    first = store.apply(req_patch()).resolved["$r1"]
    store.commit("P1", [first])
    draft = store.apply(req_patch("Cancel ≥ 24 h before")).resolved["$r1"]
    store.reset()
    again = store.apply(req_patch("Cancel ≥ 24 h before")).resolved["$r1"]
    assert (first, draft, again) == ("REQ-001", "REQ-002", "REQ-002")


@pytest.mark.req("ENV-02", "ENV-12")
def test_one_review_item_is_approved_without_a_commit(store):
    """ADR 0014: an item's approval lives in the working model; the phase gate commits."""
    a = store.apply(req_patch()).resolved["$r1"]
    b = store.apply(req_patch("Cancel ≥ 24 h before")).resolved["$r1"]
    assert store.set_status([a], "approved") == [a]
    assert store.set_status([a], "approved") == [], "nothing to change twice"
    m = store.load()
    assert (m.requirements[a].status, m.requirements[b].status) == ("approved", "draft")
    assert git(store.root, "log", "--format=%s").splitlines() == ["init: project room-booking"]


@pytest.mark.req("ENV-02")
def test_the_model_is_replaced_atomically_so_a_reader_never_sees_half_a_file(tmp_path):
    import threading as th
    s = ArtefactStore(tmp_path / "p")
    s.init("x")
    stop, bad = th.Event(), []

    def read():
        while not stop.is_set():
            try:
                s.load()
            except ValueError as e:
                bad.append(e)
    reader = th.Thread(target=read)
    reader.start()
    for _ in range(200):
        s.save(s.load())
    stop.set()
    reader.join()
    assert not bad and not list(s.model_path.parent.glob(".*.tmp")), "no torn reads, no leftovers"
