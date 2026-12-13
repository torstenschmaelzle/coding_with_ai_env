import os
import re
from pathlib import Path

import pytest

from env.render import RenderError, render, to_svg
from env.render.svg import find_jar

GOLDEN = Path(__file__).parent / "golden"
UPDATE = os.environ.get("UPDATE_GOLDEN") == "1"


def check_golden(name: str, text: str):
    path = GOLDEN / name
    if UPDATE or not path.exists():
        path.write_text(text, encoding="utf-8")
    assert text == path.read_text(encoding="utf-8"), f"{name} changed — inspect, then UPDATE_GOLDEN=1"


@pytest.mark.req("ENV-20")
def test_use_case_diagram_golden(booking_model):
    check_golden("use-cases.puml", render("use_case", booking_model))


@pytest.mark.req("ENV-20")
def test_class_diagram_golden(booking_model):
    check_golden("design-classes.puml", render("class", booking_model))


@pytest.mark.req("ENV-06", "ENV-24")
def test_every_element_carries_its_id_as_link(booking_model):
    uc, cls = render("use_case", booking_model), render("class", booking_model)
    for eid in [*booking_model.actors, *booking_model.use_cases]:
        assert f"[[#{eid}" in uc, eid
    ids = [*booking_model.classes, *booking_model.enums, *booking_model.associations]
    ids += [m.id for c in booking_model.classes.values() for m in (*c.attributes, *c.operations)]
    for eid in ids:
        if eid != "ASC-002":  # an unlabeled dependency has no text to click
            assert f"[[#{eid}" in cls, eid


def test_rendering_is_deterministic(booking_model):
    assert render("class", booking_model) == render("class", booking_model)


@pytest.mark.req("ENV-22")
def test_rename_shows_up_everywhere_the_operation_is_used(booking_model):
    booking_model.classes["CLS-003"].operations[0].name = "reserve"
    assert "reserve(room : Room, start : datetime) : Booking" in render("class", booking_model)


def test_highlight_marks_elements(booking_model):
    out = render("class", booking_model, highlight_ids={"CLS-002"})
    line = next(l for l in out.splitlines() if "as CLS_002" in l)
    assert "#FFF3B0" in line


def test_names_cannot_break_out_of_plantuml(booking_model):
    booking_model.classes["CLS-001"].name = 'Room" as X [[evil]]'
    out = render("class", booking_model)
    assert '"Room\' as X (evil)" as CLS_001' in out


def test_unknown_view_rejected(booking_model):
    with pytest.raises(ValueError, match="unknown view"):
        render("sequence-of-dreams", booking_model)


needs_java = pytest.mark.skipif(find_jar() is None, reason="PlantUML jar missing: python scripts/fetch_plantuml.py")


@needs_java
@pytest.mark.req("ENV-21", "ENV-06")
@pytest.mark.parametrize("view", ["use_case", "class"])
def test_svg_has_a_clickable_link_for_every_id(booking_model, view, tmp_path):
    """Spike C regression: IDs become <a href="#ID"> around the visible label, never as stray text."""
    puml = render(view, booking_model)
    svg = to_svg(puml, cache_dir=tmp_path)
    linked = set(re.findall(r'href="#([A-Z]+-\d+)"', svg))
    assert linked == set(re.findall(r"\[\[#([A-Z]+-\d+)", puml))
    assert not re.search(r">#[A-Z]+-\d+</text>", svg), "an ID leaked into the visible text"
    assert "Dot executable" not in svg, "must render without Graphviz (smetana)"


@needs_java
@pytest.mark.req("ENV-21")
def test_labels_with_brackets_braces_and_ampersands_render_verbatim(booking_model, tmp_path):
    booking_model.classes["CLS-001"].attributes[0].name = "tags & notes"
    svg = to_svg(render("class", booking_model), cache_dir=tmp_path)
    visible = " ".join(re.findall(r">([^<>]+)</text>", svg)).replace("&amp;", "&")
    assert "find_free() : list[Room] {static}" in visible
    assert "tags & notes : str" in visible


@needs_java
@pytest.mark.req("ENV-21")
def test_svg_cache_avoids_rerendering(booking_model, tmp_path):
    puml = render("use_case", booking_model)
    first = to_svg(puml, cache_dir=tmp_path)
    assert len(list(tmp_path.glob("*.svg"))) == 1
    (next(tmp_path.glob("*.svg"))).write_text("<svg>cached</svg>")
    assert to_svg(puml, cache_dir=tmp_path) == "<svg>cached</svg>"
    assert first.startswith("<?xml") or first.startswith("<svg")


@needs_java
@pytest.mark.req("ENV-05")
def test_broken_plantuml_raises_render_error(tmp_path):
    with pytest.raises(RenderError, match="line"):
        to_svg("@startuml\nclass {{{ \n@enduml\n", cache_dir=tmp_path)


@pytest.mark.req("ENV-20", "ENV-50")
def test_the_deployment_draws_only_paths_between_nodes_and_the_manifests_inside_the_artifact():
    """Room booking 2026-12-06: links between components (CMP_001 -- CMP_002) were drawn in the deployment as loose
    circles whose labels lay on the container's border, and the manifests note beside the artifact overlapped it."""
    from env.artefacts.model import CommPath, Component, DeployArtifact, Node, ProjectModel
    from env.render.plantuml.deployment import render_deployment
    m = ProjectModel.empty("rb")
    m.nodes["NOD-001"] = Node(id="NOD-001", name="Browser", kind="device")
    m.nodes["NOD-002"] = Node(id="NOD-002", name="App", kind="container")
    m.components["CMP-001"] = Component(id="CMP-001", name="Web API")
    m.components["CMP-002"] = Component(id="CMP-002", name="Core")
    m.artifacts["ART-001"] = DeployArtifact(id="ART-001", name="app image", node="NOD-002", manifests=["CMP-001", "CMP-002"])
    m.comm_paths["CPA-001"] = CommPath(id="CPA-001", name="http", a="NOD-001", b="NOD-002", protocol="HTTP", port=8000)
    m.comm_paths["CPA-002"] = CommPath(id="CPA-002", name="call", a="CMP-001", b="CMP-002", protocol="in-process")
    puml = render_deployment(m)
    assert "NOD_001 -- NOD_002 : HTTP :8000" in puml and "CMP_001" not in puml and "note" not in puml
    assert "manifests: Web API, Core" in puml.split('artifact "', 1)[1].split('" as ART_001', 1)[0]


@pytest.mark.req("ENV-20")
def test_a_type_that_refers_to_an_element_shows_its_name_not_its_id():
    """Room booking run 13: the class diagram showed `role : ENM-001`."""
    from env.artefacts.model import TypeRef
    from env.render.plantuml.classes import type_label
    names = {"ENM-001": "Role", "CLS-002": "Room"}
    assert type_label(TypeRef(name="ENM-001"), names) == "Role"
    assert type_label(TypeRef(name="Room", ref="CLS-002", collection="list"), names) == "list[Room]"
    assert type_label(TypeRef(name="int"), names) == "int"


@pytest.mark.req("ENV-21")
def test_a_scaled_diagram_keeps_its_proportions():
    """Room booking run 13: shrunk to the page width, PlantUML's pinned height stretched every letter."""
    from env.render.svg import scalable
    svg = ('<svg style="width:2555px;height:1107px;background:#FFFFFF;" width="2555px" height="1107px" '
           'viewBox="0 0 2555 1107" preserveAspectRatio="none"><g/></svg>')
    head = scalable(svg).split(">", 1)[0]
    assert "width:" not in head.split('style="')[1].split('"')[0] and "height:" not in head.split('style="')[1]
    assert 'preserveAspectRatio="none"' not in head and 'width="2555px"' in head


@pytest.mark.req("ENV-20")
def test_components_list_what_they_provide_and_draw_one_arrow_per_dependency(booking_model):
    """Room booking run 13: one lollipop per interface put seven labels on top of each other."""
    from env.render.plantuml.component import render_components
    puml = render_components(booking_model)
    assert "interface " not in puml or all(
        name not in {n for c in booking_model.components.values() for n in c.provides}
        for name in (l.split('"')[1] for l in puml.splitlines() if l.startswith("interface ")))
    assert all(f"provides: " in l for l in puml.splitlines()
               if l.startswith("component ") and any(c.provides for c in booking_model.components.values()
                                                       if f"as {c.id.replace('-', '_')} " in l))


@pytest.mark.req("ENV-20")
def test_routes_are_the_api_contract_and_on_the_request_not_in_the_class_diagram(booking_model):
    """A class diagram shows the controller's methods; the URL is part of the API contract (API routes view) and of
    the request that starts a sequence."""
    from env.artefacts.model import Message, Participant, SequenceDiagram
    from env.render.plantuml import diagrams, render
    m = booking_model.model_copy(deep=True)
    cls = next(c for c in m.classes.values() if c.operations)
    op = cls.operations[0]
    op.route = "POST /bookings"
    actor = next(iter(m.actors))
    m.sequences["SEQ-900"] = SequenceDiagram(id="SEQ-900", name="Book", use_case=next(iter(m.use_cases)),
                                             participants=[Participant(id="PAR-1", ref=actor),
                                                           Participant(id="PAR-2", ref=cls.id)],
                                             messages=[Message(id="MSG-1", source="PAR-1", target="PAR-2",
                                                               op_ref=op.id)])
    assert "/bookings" not in render("class", m)
    api = render("api", m)
    assert "POST" in api and "/bookings" in api and f"[[#{op.id} " in api
    assert "POST /bookings" in render("sequence:SEQ-900", m)
    assert ("api", "Development", "API routes") in diagrams(m)
