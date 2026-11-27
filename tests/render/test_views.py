"""Renderers for the views added in W2 (domain, sequence, state, component, deployment), on a full
room-booking design built by the DesignAgent builders from tests.fakes_design."""

import re

import pytest

from env.agents.design import VIEWS, DesignAgent
from env.agents.requirements import RequirementsAgent, RequirementsDraft
from env.artefacts.store import ArtefactStore
from env.render import diagrams, render, to_svg
from env.render.plantuml.common import guard
from env.render.svg import find_jar
from tests.fakes import DRAFT, scripted_llm
from tests.fakes_design import ALL
from tests.render.test_renderers import check_golden


@pytest.fixture
def design(tmp_path):
    s = ArtefactStore(tmp_path / "p")
    s.init("Room booking")
    patch, _ = RequirementsAgent(None).to_patch(RequirementsDraft(**DRAFT), [])
    s.commit("P1", list(s.apply(patch).resolved.values()))
    llm, _ = scripted_llm(tmp_path, ALL)
    for view in VIEWS:
        s.apply(DesignAgent(llm).generate(view, s.load(), "x").patch)
    return s.load()


@pytest.mark.req("ENV-20", "ENV-21")
def test_every_view_is_listed_in_4_plus_1_order(design):
    assert [(k, v) for k, v, _ in diagrams(design)] == [
        ("use_case", "Scenarios"), ("domain", "Logical"), ("class", "Logical"), ("state:SM-001", "Logical"),
        ("sequence:SEQ-001", "Process"), ("sequence:SEQ-002", "Process"), ("component", "Development"),
        ("deployment", "Physical")]


@pytest.mark.req("ENV-20")
@pytest.mark.parametrize("key", ["domain", "sequence:SEQ-001", "state:SM-001", "component", "deployment"])
def test_view_golden(design, key):
    check_golden(f"{key.replace(':', '-')}.puml", render(key, design))


@pytest.mark.req("ENV-22")
def test_renaming_an_operation_updates_class_and_sequence_diagram(design):
    """P3 consistency: the message references OP-…, so the new name appears in both views."""
    design.classes["CLS-003"].operations[0].name = "reserve"
    assert "reserve(room : Room" in render("class", design)
    assert "reserve(room, start, end)" in render("sequence:SEQ-001", design)


@pytest.mark.req("ENV-20")
def test_business_rule_appears_by_id_in_sequence_and_state_machine(design):
    """Lakeside rule 1: the same rule (BR-001) is visible wherever it is checked."""
    assert "BR-001" in render("sequence:SEQ-001", design)
    assert "BR-001: Cancel 24 h before" in render("state:SM-001", design)


def test_alt_guards_lose_brackets_and_keep_comparisons():
    assert guard("[<= 2 h]") == "≤ 2 h" and guard("[valid]") == "valid" and guard("a > b") == "a > b"


@pytest.mark.skipif(find_jar() is None, reason="PlantUML jar missing: python scripts/fetch_plantuml.py")
@pytest.mark.req("ENV-21", "ENV-06")
def test_every_diagram_renders_with_clickable_ids(design, tmp_path):
    for key, _, _ in diagrams(design):
        puml = render(key, design)
        svg = to_svg(puml, cache_dir=tmp_path)
        assert "Syntax Error" not in svg, key
        linked, expected = set(re.findall(r'href="#([A-Z]+-\d+)"', svg)), set(re.findall(r"\[\[#([A-Z]+-\d+)", puml))
        # PlantUML drops the link of a participant created mid-scenario (`create participant … [[#ID]]`);
        # that class stays clickable in the class diagram and its create message stays clickable here.
        created = set(re.findall(r"^create participant .*\[\[#([A-Z]+-\d+)\]\]", puml, re.M))
        assert linked <= expected and expected - linked <= created, (key, expected - linked)
        assert not re.search(r">#[A-Z]+-\d+</text>", svg), f"{key}: an ID leaked into the visible text"
    seq = to_svg(render("sequence:SEQ-001", design), cache_dir=tmp_path)
    # PlantUML writes ≤ as an entity or as UTF-8, depending on the JVM's default charset
    assert "&#8804; 2 h" in seq or "≤ 2 h" in seq, "the alt guard is visible, not swallowed as a link"
