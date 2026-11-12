import pytest

from env.artefacts.model import ProjectModel, TraceLink
from env.artefacts.ops import ModelOp, ModelPatch, apply_patch
from env.artefacts.validate import validate


@pytest.mark.req("ENV-24")
def test_dangling_reference_is_reported():
    m = ProjectModel.empty("x")
    m = apply_patch(m, ModelPatch(agent="a", phase="P2", summary="s", ops=[
        ModelOp(op="add", kind="actor", id="$u", fields={"name": "Student"}, reason="r"),
        ModelOp(op="add", kind="use_case", id="$uc", fields={"name": "Book", "primary_actor": "$u"}, reason="r"),
    ])).model
    assert validate(m) == []
    del m.actors["ACT-001"]
    findings = validate(m)
    assert [(f.severity, f.code, f.ids) for f in findings] == [("error", "dangling_ref", ["UC-001", "ACT-001"])]


def test_trace_link_to_missing_element_is_reported():
    m = ProjectModel.empty("x")
    m.traces.append(TraceLink(source="CLS-001", target="REQ-001", type="realises"))
    assert {f.code for f in validate(m)} == {"dangling_ref"}
