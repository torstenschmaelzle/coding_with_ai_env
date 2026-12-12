"""The web API is part of the design: every operation of a «controller» carries its route (ADR 0032).

Room booking run 2026-12-05: the design had `RoomController.get_rooms()` but no URLs; P4 made one staff-only
`GET /api/rooms`, the booking tests needed it as a student, and no code could pass both. Routes in the design are
reviewed in P2, and P4 must implement exactly them."""
import pytest

from env.adapters.python import PythonAdapter
from env.agents.code import missing_routes
from env.artefacts.model import DesignClass, Operation, Parameter, ProjectModel, TypeRef
from env.consistency.rules import check


def op(oid, name, route=None, params=()):
    return Operation(id=oid, name=name, route=route,
                     params=[Parameter(name=p, type=TypeRef(name="int")) for p in params])


def web(*ops):
    m = ProjectModel.empty("x")
    m.classes["CLS-001"] = DesignClass(id="CLS-001", name="RoomController", stereotype="controller",
                                       operations=list(ops))
    return m


def api(m):
    return [f for f in check(m, ["classes"]) if f.rule == "API"]


@pytest.mark.req("ENV-24")
def test_a_controller_operation_without_a_route_in_a_web_design_is_a_finding():
    found = api(web(op("OP-001", "get_rooms", "GET /api/rooms"), op("OP-002", "post_book")))
    assert [f.ids for f in found] == [("CLS-001", "OP-002")] and "post_book" in found[0].message


@pytest.mark.req("ENV-24")
def test_the_same_route_twice_and_a_path_parameter_the_operation_lacks_are_findings():
    found = api(web(op("OP-001", "get_rooms", "GET /api/rooms"), op("OP-002", "list_rooms", "get /api/rooms"),
                    op("OP-003", "cancel", "POST /api/bookings/{booking_id}/cancel", params=("id",))))
    text = " | ".join(f.message for f in found)
    assert "GET /api/rooms" in text and "twice" in text
    assert "{booking_id}" in text


@pytest.mark.req("ENV-24")
def test_a_design_without_routes_is_not_a_web_design_and_has_no_api_findings():
    assert api(web(op("OP-001", "get_rooms"), op("OP-002", "post_book"))) == []


@pytest.mark.req("ENV-24")
def test_a_route_that_is_not_method_and_path_is_a_finding():
    assert "METHOD /path" in api(web(op("OP-001", "get_rooms", "/api/rooms")))[0].message


@pytest.mark.req("ENV-30", "ENV-31")
def test_the_skeleton_names_the_route_so_code_and_tests_build_from_it():
    m = web(op("OP-001", "get_rooms", "GET /api/rooms"))
    source = PythonAdapter().scaffold(m)["app/room_controller.py"]
    assert "route: GET /api/rooms" in source


@pytest.mark.req("ENV-30", "ENV-31")
def test_p4_names_every_designed_route_the_entry_point_lacks():
    m = web(op("OP-001", "get_rooms", "GET /api/rooms"),
            op("OP-002", "cancel", "POST /api/bookings/{booking_id}/cancel", params=("booking_id",)))
    main = ("from fastapi import FastAPI\napp = FastAPI()\n\n@app.get('/api/rooms')\ndef rooms():\n    return []\n\n"
            "@app.post('/api/bookings/{bid}/cancel')\ndef c(bid: int):\n    return {}\n")
    assert missing_routes(m, {"app/main.py": main}) == []
    assert missing_routes(m, {"app/main.py": main.replace("/api/rooms", "/rooms")}) == [
        "GET /api/rooms → RoomController.get_rooms"]


@pytest.mark.req("ENV-24")
def test_a_controller_constructor_needs_no_route():
    """Departure board rerun 2026-12-12 (CR-006, 'the controller gets its service from the composition root'): the
    rule asked a route of BoardController.__init__, the DesignAgent dropped the constructor again, and the
    controller kept building its own service."""
    assert api(web(op("OP-001", "get_rooms", "GET /api/rooms"), op("OP-002", "__init__", params=("service",)))) == []
