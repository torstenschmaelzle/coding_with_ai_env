import pytest

from env.artefacts.model import ProjectModel
from env.artefacts.ops import ModelOp, ModelPatch, apply_patch


def op(element_kind, handle, /, **fields):
    return ModelOp(op="add", kind=element_kind, id=handle, fields=fields, reason="fixture")


@pytest.fixture
def booking_model() -> ProjectModel:
    """A small but complete room-booking design: actors, use cases, classes, enum, associations."""
    ops = [
        op("requirement", "$r1", name="Book a room", kind="functional"),
        op("actor", "$student", name="Student"),
        op("actor", "$cal", name="HSG Calendar", kind="system"),
        op("actor", "$admin", name="Room admin"),
        op("use_case", "$book", name="Book room", primary_actor="$student", secondary_actors=["$cal"]),
        op("use_case", "$check", name="Check availability", primary_actor="$student"),
        op("use_case", "$cancel", name="Cancel booking", primary_actor="$student"),
        op("use_case", "$block", name="Block room for exam", primary_actor="$admin"),
        op("use_case", "$notify", name="Notify waiting list", primary_actor="$student"),
        op("enumeration", "$status", name="BookingStatus", literals=["REQUESTED", "CONFIRMED", "CANCELLED"]),
        op("design_class", "$room", name="Room", stereotype="entity", attributes=[
            {"id": "$rname", "name": "name", "type": {"name": "str"}},
            {"id": "$cap", "name": "capacity", "type": {"name": "int"}}]),
        op("design_class", "$bk", name="Booking", stereotype="entity", attributes=[
            {"id": "$start", "name": "start", "type": {"name": "datetime"}},
            {"id": "$st", "name": "status", "type": {"name": "BookingStatus", "ref": "$status"}}],
           operations=[{"id": "$cancel_op", "name": "cancel", "params": [{"name": "now", "type": {"name": "datetime"}}],
                        "returns": {"name": "None"}}]),
        op("design_class", "$svc", name="BookingService", stereotype="service", operations=[
            {"id": "$book_op", "name": "book", "params": [{"name": "room", "type": {"name": "Room", "ref": "$room"}},
                                                          {"name": "start", "type": {"name": "datetime"}}],
             "returns": {"name": "Booking", "ref": "$bk"}},
            {"id": "$find_op", "name": "find_free", "returns": {"name": "Room", "ref": "$room", "collection": "list"},
             "static": True}]),
        op("design_class", "$repo", name="BookingRepository", stereotype="interface", operations=[
            {"id": "$save", "name": "save", "params": [{"name": "b", "type": {"name": "Booking", "ref": "$bk"}}],
             "abstract": True}]),
        op("design_class", "$sql", name="SqlBookingRepository", stereotype="repository", implements=["$repo"]),
        op("association", "$a1", name="for", source="$bk", target="$room", label="for", mult_source="*", mult_target="1"),
        op("association", "$a2", name="uses", kind="dependency", source="$svc", target="$repo"),
        op("association", "$a3", name="holds", kind="composition", source="$room", target="$bk", label="holds",
           mult_source="1", mult_target="*"),
    ]
    model = apply_patch(ProjectModel.empty("HSG room booking"), ModelPatch(agent="t", phase="P2", ops=ops)).model
    model.use_cases["UC-001"].includes.append("UC-002")
    model.use_cases["UC-005"].extends.append("UC-003")
    return ProjectModel.model_validate(model.model_dump())
