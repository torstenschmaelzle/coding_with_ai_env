import pytest

from env.artefacts.model import ProjectModel
from env.artefacts.ops import ModelOp, ModelPatch, PatchError, apply_patch


def patch(*ops, agent="RequirementsAgent", phase="P1", provenance="LIVE"):
    return ModelPatch(agent=agent, phase=phase, ops=list(ops), summary="test", provenance=provenance)


def add_req(handle="$r1", name="Booking lasts at most 2 h", **extra):
    return ModelOp(op="add", kind="requirement", id=handle,
                   fields={"name": name, "kind": "functional", **extra}, reason="from description")


@pytest.fixture
def empty():
    return ProjectModel.empty("room-booking")


@pytest.mark.req("ENV-06")
def test_add_assigns_ids_in_code_and_resolves_handles(empty):
    result = apply_patch(empty, patch(
        add_req(),
        ModelOp(op="add", kind="acceptance_criterion", id="$a1",
                fields={"parent": "$r1", "given": "a free room", "when": "I book 3 h", "then": "it is rejected"},
                reason="AC from clarification"),
        ModelOp(op="add", kind="actor", id="$u", fields={"name": "Student"}, reason="primary actor"),
        ModelOp(op="add", kind="use_case", id="$uc", fields={"name": "Book room", "primary_actor": "$u"},
                reason="covers REQ"),
        ModelOp(op="link", kind="trace", id="$uc", fields={"target": "$r1", "type": "realises"}, reason="UC realises REQ"),
    ))
    m = result.model
    assert result.resolved == {"$r1": "REQ-001", "$a1": "AC-001", "$u": "ACT-001", "$uc": "UC-001"}
    assert m.requirements["REQ-001"].acceptance[0].id == "AC-001"
    assert m.use_cases["UC-001"].primary_actor == "ACT-001"
    assert [(t.source, t.target, t.type) for t in m.traces] == [("UC-001", "REQ-001", "realises")]
    assert m.meta.counters == {"REQ": 1, "AC": 1, "ACT": 1, "UC": 1}
    assert m.requirements["REQ-001"].provenance == "LIVE"
    assert m.requirements["REQ-001"].status == "draft"
    assert empty.requirements == {}, "apply_patch must not mutate its input"


@pytest.mark.req("ENV-06")
def test_handles_inside_nested_lists_get_field_specific_prefixes(empty):
    r = apply_patch(empty, patch(ModelOp(op="add", kind="design_class", id="$c", fields={
        "name": "Booking",
        "attributes": [{"id": "$a", "name": "start", "type": {"name": "datetime"}}],
        "operations": [{"id": "$o", "name": "cancel", "rule_refs": []}],
    }, reason="entity"), phase="P2", agent="DesignAgent"))
    cls = r.model.classes["CLS-001"]
    assert (cls.attributes[0].id, cls.operations[0].id) == ("ATT-001", "OP-001")


def test_unknown_handle_is_an_error(empty):
    with pytest.raises(PatchError, match=r"\$nope"):
        apply_patch(empty, patch(ModelOp(op="add", kind="use_case", id="$uc",
                                         fields={"name": "Book", "primary_actor": "$nope"}, reason="x")))


def test_llm_cannot_choose_ids_for_new_elements(empty):
    with pytest.raises(PatchError, match="handle"):
        apply_patch(empty, patch(add_req(handle="REQ-777")))


def test_extra_fields_are_rejected(empty):
    with pytest.raises(PatchError, match="colour"):
        apply_patch(empty, patch(add_req(colour="red")))


@pytest.mark.req("ENV-12")
def test_update_rename_and_reapproval(empty):
    m = apply_patch(empty, patch(add_req())).model
    m.requirements["REQ-001"].status = "approved"
    r = apply_patch(m, patch(
        ModelOp(op="update", kind="requirement", id="REQ-001", fields={"priority": "should"}, reason="dev edit"),
        ModelOp(op="rename", kind="requirement", id="REQ-001", fields={"name": "Max booking length"}, reason="clearer"),
        provenance="EDITED"))
    req = r.model.requirements["REQ-001"]
    assert (req.priority, req.name, req.provenance) == ("should", "Max booking length", "EDITED")
    assert req.status == "draft", "a changed approved element needs re-approval"
    assert [c.op for c in r.changes] == ["update", "rename"]
    assert r.changes[1].before["name"] == "Booking lasts at most 2 h"


def test_update_nested_element_by_global_id(empty):
    m = apply_patch(empty, patch(add_req(acceptance=[{"id": "$a", "given": "g", "when": "w", "then": "t"}]))).model
    r = apply_patch(m, patch(ModelOp(op="update", kind="acceptance_criterion", id="AC-001",
                                     fields={"then": "it is rejected with a message"}, reason="sharper oracle")))
    assert r.model.requirements["REQ-001"].acceptance[0].then == "it is rejected with a message"


def test_remove_never_reuses_ids(empty):
    m = apply_patch(empty, patch(add_req())).model
    m = apply_patch(m, patch(ModelOp(op="remove", kind="requirement", id="REQ-001", reason="duplicate"))).model
    assert m.requirements == {}
    m = apply_patch(m, patch(add_req())).model
    assert list(m.requirements) == ["REQ-002"]


def test_unlink(empty):
    m = apply_patch(empty, patch(
        add_req(), ModelOp(op="add", kind="business_rule", id="$b", fields={"name": "24h", "condition": "start - now >= 24h"}, reason="r"),
        ModelOp(op="link", kind="trace", id="$b", fields={"target": "$r1", "type": "derives"}, reason="r"))).model
    m = apply_patch(m, patch(ModelOp(op="unlink", kind="trace", id="BR-001",
                                     fields={"target": "REQ-001", "type": "derives"}, reason="wrong link"))).model
    assert m.traces == []


def test_operations_on_missing_ids_fail(empty):
    with pytest.raises(PatchError, match="REQ-009"):
        apply_patch(empty, patch(ModelOp(op="update", kind="requirement", id="REQ-009", fields={"name": "x"}, reason="x")))


@pytest.mark.req("ENV-02", "ENV-12")
def test_a_patch_cannot_approve_an_element(empty):
    """Review 2026-11-19: an `update` could set status "approved" and skip the developer's gate."""
    m = apply_patch(empty, patch(add_req())).model
    with pytest.raises(PatchError, match="approval happens at a gate"):
        apply_patch(m, patch(ModelOp(op="update", kind="requirement", id="REQ-001", fields={"status": "approved"},
                                     reason="looks good")))
    r = apply_patch(m, patch(ModelOp(op="update", kind="requirement", id="REQ-001", fields={"status": "suspect"},
                                     reason="upstream changed")))
    assert r.model.requirements["REQ-001"].status == "suspect", "other status changes stay possible"
