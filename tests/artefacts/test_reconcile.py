"""A regenerated view becomes a delta that keeps IDs (ADR 0013/0014)."""

import copy

import pytest

from env.agents.design import BUILDERS, ClassDraft
from env.artefacts.ops import apply_patch
from env.artefacts.reconcile import reconcile
from env.artefacts.validate import validate
from tests.fakes_design import CLASSES
from tests.render.test_views import design  # noqa: F401  (fixture)

KINDS = ["design_class", "association", "enumeration"]


def regenerate(model, draft):
    """What the DesignAgent builds for the class view from `draft`, as fresh adds."""
    from env.artefacts.ops import ModelPatch
    b = BUILDERS["classes"](ClassDraft(**draft), model)
    return ModelPatch(agent="DesignAgent", phase="P2", ops=b.ops)


def approve_all(model):
    for c in (model.classes, model.associations, model.enums):
        for el in c.values():
            el.status = "approved"
    return model


@pytest.mark.req("ENV-22", "ENV-06")
def test_the_same_view_again_changes_nothing(design):
    m = approve_all(design.model_copy(deep=True))
    delta = reconcile(m, regenerate(m, CLASSES), KINDS)
    assert [o for o in delta.ops if o.op != "link"] == [], [o.model_dump() for o in delta.ops]
    assert {c.status for c in apply_patch(m, delta).model.classes.values()} == {"approved"}, "unchanged stays approved"


@pytest.mark.req("ENV-22", "ENV-06")
def test_a_changed_class_keeps_its_id_and_its_members_ids(design):
    m = approve_all(design.model_copy(deep=True))
    booking = next(c for c in m.classes.values() if c.name == "Booking")
    draft = copy.deepcopy(CLASSES)
    draft["classes"][1]["attributes"].append({"name": "note", "type": "str"})
    delta = reconcile(m, regenerate(m, draft), KINDS)
    assert [(o.op, o.id) for o in delta.ops if o.op != "link"] == [("update", booking.id)]
    new = apply_patch(m, delta).model.classes[booking.id]
    old_ids = {a.name: a.id for a in booking.attributes}
    assert {a.name: a.id for a in new.attributes if a.name in old_ids} == old_ids, "members keep their IDs"
    assert new.status == "draft", "a changed element needs approval again"
    assert {c.status for cid, c in apply_patch(m, delta).model.classes.items() if cid != booking.id} == {"approved"}


@pytest.mark.req("ENV-22", "ENV-24")
def test_a_removed_class_takes_its_associations_and_references_with_it(design):
    m = design.model_copy(deep=True)
    room = next(c for c in m.classes.values() if c.name == "Room")
    draft = copy.deepcopy(CLASSES)
    draft["classes"] = [c for c in draft["classes"] if c["name"] != "Room"]
    draft["classes"][0]["attributes"] = [a for a in draft["classes"][0]["attributes"] if a["type"] != "Room"]
    draft["classes"][1]["operations"][0]["params"] = [p for p in draft["classes"][1]["operations"][0]["params"]
                                                      if p["type"] != "Room"]
    draft["associations"] = [a for a in draft["associations"] if "C1" not in (a["source"], a["target"])]
    delta = reconcile(m, regenerate(m, draft), KINDS)
    after = apply_patch(m, delta).model
    assert room.id not in after.classes
    assert all(room.id not in (a.source, a.target) for a in after.associations.values())
    assert [f.message for f in validate(after)] == [], "the model stays consistent"
    assert all(t.source != room.id and t.target != room.id for t in after.traces)


@pytest.mark.req("ENV-22", "ENV-24")
def test_an_operation_moved_to_another_class_leaves_no_message_calling_the_old_one(design):
    m = design.model_copy(deep=True)
    booking = next(c for c in m.classes.values() if c.name == "Booking")
    cancel = next(o.id for o in booking.operations if o.name == "cancel")
    assert any(msg.op_ref == cancel for s in m.sequences.values() for msg in s.messages), "the fixture calls it"
    draft = copy.deepcopy(CLASSES)
    draft["classes"][2]["operations"].append(draft["classes"][1]["operations"].pop(0))  # Booking → BookingService
    after = apply_patch(m, reconcile(m, regenerate(m, draft), KINDS)).model
    assert cancel not in {o.id for c in after.classes.values() for o in c.operations}
    assert all(msg.op_ref != cancel for s in after.sequences.values() for msg in s.messages)
    assert [f.message for f in validate(after) if f.severity == "error"] == [], "the model stays consistent"
