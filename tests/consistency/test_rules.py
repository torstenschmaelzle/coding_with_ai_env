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


def _returns_model(answer: str, declared: str | None = "Expense", collection: str | None = None):
    """The expense-tracker contradiction (live run 2026-12-03): the class diagram says add_expense -> Expense, the
    sequence has the service answer the controller with a PageView. Code and tests were built from both."""
    from env.artefacts.model import (Message, Participant, ProjectModel, SequenceDiagram, TypeRef)
    m = ProjectModel.empty("expenses")
    m.classes["CLS-001"] = DesignClass(id="CLS-001", name="Expense", stereotype="entity")
    m.classes["CLS-007"] = DesignClass(id="CLS-007", name="PageView", stereotype="dto")
    m.classes["CLS-009"] = DesignClass(id="CLS-009", name="ValidationError", stereotype="dto")
    m.classes["CLS-005"] = DesignClass(id="CLS-005", name="ExpenseService", stereotype="service", operations=[
        Operation(id="OP-020", name="add_expense", returns=TypeRef(name=declared, collection=collection) if declared else None),
        Operation(id="OP-022", name="build_page", returns=TypeRef(name="PageView", ref="CLS-007"))])
    m.classes["CLS-006"] = DesignClass(id="CLS-006", name="ExpenseController", stereotype="controller", operations=[
        Operation(id="OP-024", name="add", returns=TypeRef(name="PageView", ref="CLS-007"))])
    m.sequences["SEQ-001"] = SequenceDiagram(id="SEQ-001", name="Add expense", use_case="UC-001", participants=[
        Participant(id="PAR-001", ref="ACT-001"), Participant(id="PAR-002", ref="CLS-006"),
        Participant(id="PAR-003", ref="CLS-005")], messages=[
        Message(id="MSG-001", source="PAR-001", target="PAR-002", op_ref="OP-024"),
        Message(id="MSG-002", source="PAR-002", target="PAR-003", op_ref="OP-020"),
        Message(id="MSG-013", source="PAR-003", target="PAR-003", kind="self", op_ref="OP-022"),
        Message(id="MSG-019", source="PAR-003", target="PAR-002", kind="return", args=answer, alt_group="g",
                alt_guard="[invalid]"),
        Message(id="MSG-082", source="PAR-003", target="PAR-002", kind="return", args=answer),
        Message(id="MSG-020", source="PAR-002", target="PAR-001", kind="return", args="page")])
    return m


@pytest.mark.req("ENV-23", "ENV-24")
def test_l6_a_sequence_returns_what_the_class_diagram_declares():
    found = check(_returns_model("PageView"), ["classes", "sequences"])
    l6 = [f for f in found if f.rule == "L6"]
    assert [f.ids for f in l6] == [("SEQ-001", "CLS-005", "OP-020")], "one finding for the operation, not per message"
    assert "ExpenseService.add_expense" in l6[0].message and "PageView" in l6[0].message
    assert "-> Expense" in l6[0].message and "MSG-019" in l6[0].message


@pytest.mark.req("ENV-23", "ENV-24")
@pytest.mark.parametrize("answer, declared, collection", [
    ("Expense", "Expense", None),          # agrees
    ("expense", "Expense", None),          # a variable name, not a type: nothing to compare
    ("list[Expense]", "Expense", "list"),  # the declared collection of that type
    ("", None, None),                      # a plain return arrow of an operation that returns nothing
    ("ValidationError", "Expense", None),  # an error on the return arrow: the operation raises it
    # room booking 2026-12-05: an error label whose message names a class is still a raise, not that class
    ("ValidationException: PageView duration must be at most 2 hours", "Expense", "list"),
    ("ValidationError: the PageView could not be built", "Expense", None),
    ("error: PageView not found", "Expense", None),        # a sentence names no type
    ("message: 'PageView cancelled'", "Expense", None),
    ("Expense", "CLS-001", None),  # 2026-12-12: the declared type held as the class ID, the arrow says its name
])
def test_l6_stays_quiet_when_the_return_agrees_or_names_no_type(answer, declared, collection):
    assert not [f for f in check(_returns_model(answer, declared, collection), ["classes", "sequences"])
                if f.rule == "L6"]


@pytest.mark.req("ENV-23", "ENV-24")
def test_l6_an_operation_that_returns_nothing_cannot_answer_with_a_type():
    l6 = [f for f in check(_returns_model("PageView", None), ["classes", "sequences"]) if f.rule == "L6"]
    assert len(l6) == 1 and "-> None" in l6[0].message
