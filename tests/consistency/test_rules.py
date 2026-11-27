"""The consistency pass (ADR 0017): Lakeside L1, L2, L4, L5 and coverage, one rule at a time."""

import pytest

from env.artefacts.model import AcceptedDeviation, DesignClass, Operation
from env.consistency.rules import accepted_keys, check
from tests.render.test_views import design  # noqa: F401  (fixture)


def rules(model, generated=None):
    return {(f.rule, f.ids) for f in check(model, generated, accepted_keys(model))}


@pytest.mark.req("ENV-24")
def test_the_fixture_design_is_consistent(design):
    assert rules(design) == set()


@pytest.mark.req("ENV-24")
def test_l1_a_guard_rule_must_be_enforced_somewhere(design):
    m = design.model_copy(deep=True)
    for c in m.classes.values():
        for o in c.operations:
            o.rule_refs = []
    for s in m.sequences.values():
        for msg in s.messages:
            msg.rule_ref = None
    assert ("L1", ("SM-001", "BR-001")) in rules(m)


@pytest.mark.req("ENV-24")
def test_l2_sequence_participants_are_in_a_component_on_a_node(design):
    m = design.model_copy(deep=True)
    m.classes["CLS-003"].component = None
    m.artifacts.clear()
    found = rules(m)
    assert ("L2", ("CLS-003",)) in found and ("L2", ("CMP-001",)) in found


@pytest.mark.req("ENV-24")
def test_l4_states_are_the_status_enum(design):
    m = design.model_copy(deep=True)
    m.enums["ENM-001"].literals.append("EXPIRED")
    assert ("L4", ("SM-001", "ENM-001")) in rules(m)


@pytest.mark.req("ENV-24")
def test_l5_every_use_case_actor_is_in_a_sequence(design):
    m = design.model_copy(deep=True)
    uc = next(iter(m.use_cases.values()))
    uc.secondary_actors = ["ACT-002"]  # Staff takes part, but no sequence shows Staff
    assert ("L5", ("ACT-002",)) in rules(m)


@pytest.mark.req("ENV-24", "ENV-22")
def test_coverage_classes_use_cases_and_requirements(design):
    m = design.model_copy(deep=True)
    m.classes["CLS-009"] = DesignClass(id="CLS-009", name="Scoreboard", stereotype="service",
                                       operations=[Operation(id="OP-099", name="best")])
    m.sequences.pop("SEQ-002")
    m.traces = [t for t in m.traces if t.target != "REQ-002"]
    found = rules(m)
    assert ("COV-SEQ", ("CLS-009",)) in found and ("COV-CMP", ("CLS-009",)) in found, "a class only one view knows"
    assert ("COV-UC", ("UC-002",)) in found and ("COV-REQ", ("REQ-002",)) in found
    m.classes["CLS-009"].stereotype = "entity"
    assert ("COV-SEQ", ("CLS-009",)) not in rules(m), "data-only classes need no sequence"


@pytest.mark.req("ENV-24")
def test_only_generated_views_are_checked_and_accepted_findings_stay_quiet(design):
    m = design.model_copy(deep=True)
    m.sequences.clear()
    assert ("COV-UC", ("UC-001",)) in rules(m)
    assert not {r for r, _ in rules(m, ["use_cases", "domain", "classes"]) if r in ("COV-UC", "COV-SEQ", "L5")}, \
        "no sequence rule before the sequences exist"
    m.deviations["DEV-001"] = AcceptedDeviation(id="DEV-001", name="kept", finding="COV-UC:UC-001", refs=["UC-001"])
    assert ("COV-UC", ("UC-001",)) not in rules(m)
