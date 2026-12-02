"""The test plan (ADR 0025): derived from requirements AND design, deterministic — no LLM decides what is tested."""

import pytest

from env.artefacts.model import (AcceptanceCriterion, BusinessRule, DesignClass, FlowStep, Message, Operation,
                                 Parameter, Participant, ProjectModel, Requirement, SequenceDiagram, TraceLink,
                                 TypeRef, UseCase)
from env.artefacts import model
from env.testing.derive import derive_test_plan
from env.testing.webapi import web_api

LEVELS = set(model.TestCase.model_fields["level"].annotation.__args__)


@pytest.fixture(scope="module")
def booking(tmp_path_factory):
    """The room-booking fixture design (tests.fakes + tests.fakes_design) as approved after P2."""
    from env.artefacts.store import ArtefactStore
    from env.llm.client import LLMClient
    from env.llm.config import LLMConfig
    from env.orchestrator.runner import RunManager
    from tests.fakes import DRAFT, NO_QUESTIONS, ScriptedTransport
    from tests.fakes_design import ALL
    from tests.orchestrator.test_p2_flow import approve_through
    tmp = tmp_path_factory.mktemp("booking")
    t = ScriptedTransport({"requirements.clarify": [NO_QUESTIONS], "requirements.draft": [DRAFT], **ALL})
    llm = LLMClient(LLMConfig(api_key="x", mode="live", cache_path=tmp / "llm.sqlite"), t)
    m = RunManager(tmp / "home", llm, phases=("P1", "P2"))
    run = m.start("Room booking", "Students book rooms.")
    approve_through(m, run, ("P1", "P2"))
    m.wait(run)
    return ArtefactStore(m.view(run).values["project_root"]).load()


@pytest.mark.req("ENV-40")
def test_the_room_booking_plan_covers_every_requirement_operation_and_sequence(booking):
    plan = derive_test_plan(booking)
    cases = [c for cs in plan.values() for c in cs]
    criteria = sum(len(r.acceptance) for r in booking.requirements.values())
    assert criteria == 2 and len(cases) >= 5 * criteria, f"{len(cases)} cases: far more than one per criterion"
    assert set(plan) | set(plan.untested) == set(booking.requirements), "every requirement planned or reported"
    assert plan.untested == ["REQ-003"], "'The system should be fast' has no criterion and no design trace"
    ops = {o.id for c in booking.classes.values() if c.stereotype != "interface" for o in c.operations}
    assert ops == {"OP-001", "OP-002", "OP-003"}
    assert ops <= {c.oracle_ref for c in cases if c.kind == "unit" and c.technique == "happy path"}, "a unit case each"
    assert {c.oracle_ref for c in cases if c.kind == "unit" and c.technique == "negative"} == {"BR-001"}, \
        "Booking.cancel refers to BR-001: a unit case violates it"
    scenarios = [c for c in cases if c.kind == "scenario"]
    assert {c.oracle_ref for c in scenarios} == set(booking.sequences), "every sequence diagram is a scenario"
    seq1 = [c.oracle_quote for c in scenarios if c.oracle_ref == "SEQ-001"]
    assert len(seq1) == 2 and any("[<= 2 h]" in q for q in seq1) and any("[> 2 h]" in q for q in seq1), \
        "each branch of the alt fragment is its own path"
    assert "BookingService.book(room, start, end)" in seq1[0], "the path lists the messages as calls"
    assert {c.technique for c in cases} == {"acceptance", "boundary", "negative", "happy path", "scenario"}
    assert {c.level for c in cases} <= LEVELS
    assert not any(c.kind == "system" for c in cases), "no web API given: no system cases"


@pytest.mark.req("ENV-40")
def test_acceptance_cases_keep_their_index_and_come_first(booking):
    """Scripted and earlier answers refer to cases by index: criterion i stays case i."""
    for rid, cases in derive_test_plan(booking).items():
        acc = booking.requirements[rid].acceptance
        assert [c.oracle_ref for c in cases[:len(acc)]] == [a.id for a in acc]
        assert all(c.technique == "acceptance" for c in cases[:len(acc)])


def _model() -> ProjectModel:
    m = ProjectModel.empty("todo")
    m.requirements["REQ-001"] = Requirement(id="REQ-001", name="Add task", kind="functional",
                                            description="A user adds a task with a title.")
    m.requirements["REQ-002"] = Requirement(id="REQ-002", name="Title length", kind="functional", acceptance=[
        AcceptanceCriterion(id="AC-001", given="an empty list", when="a user adds a task titled 'Milk'",
                            then="the list shows 'Milk'"),
        AcceptanceCriterion(id="AC-002", given="an empty list", when="a user adds a title of 101 characters",
                            then="the task is rejected")])
    m.rules["BR-001"] = BusinessRule(id="BR-001", name="Title limit", condition="1 <= len(title) <= 100")
    s = TypeRef(name="str")
    m.classes["CLS-001"] = DesignClass(id="CLS-001", name="TaskService", stereotype="service", operations=[
        Operation(id="OP-001", name="add", params=[Parameter(name="title", type=s)], returns=TypeRef(name="Task"),
                  rule_refs=["BR-001"]),
        Operation(id="OP-002", name="helper", abstract=True)])
    m.classes["CLS-002"] = DesignClass(id="CLS-002", name="Store", stereotype="interface",
                                       operations=[Operation(id="OP-003", name="save")])
    m.use_cases["UC-001"] = UseCase(id="UC-001", name="Add task", primary_actor="ACT-001",
                                    main_flow=[FlowStep(n="1", text="User enters a title")],
                                    alt_flows={"too long": [FlowStep(n="1a", text="System rejects", rule_ref="BR-001")]})
    m.sequences["SEQ-001"] = SequenceDiagram(id="SEQ-001", name="Add", use_case="UC-001", participants=[
        Participant(id="PAR-001", ref="ACT-001"), Participant(id="PAR-002", ref="CLS-001")], messages=[
        Message(id="MSG-001", source="PAR-001", target="PAR-002", op_ref="OP-001", args="'Milk'")])
    m.traces += [TraceLink(source="OP-001", target="REQ-001", type="realises"),
                 TraceLink(source="BR-001", target="REQ-002", type="derives"),
                 TraceLink(source="UC-001", target="REQ-001", type="realises")]
    return m


@pytest.mark.req("ENV-40")
def test_criteria_and_rules_give_boundary_and_negative_cases():
    plan = derive_test_plan(_model())
    req2 = [(c.technique, c.oracle_ref) for c in plan["REQ-002"]]
    assert req2[:2] == [("acceptance", "AC-001"), ("acceptance", "AC-002")]
    assert ("boundary", "AC-002") in req2, "101 characters names a limit"
    assert ("negative", "AC-001") in req2, "a promised outcome gets a negative case"
    assert ("negative", "AC-002") not in req2, "a rejection criterion is the negative case itself"
    assert ("negative", "BR-001") in req2 and ("boundary", "BR-001") in req2, "the rule derived from it"


@pytest.mark.req("ENV-40")
def test_a_requirement_without_criteria_is_still_tested_through_the_design():
    """Live to-do run: 'Add task' got no test at all, and nothing warned."""
    plan = derive_test_plan(_model())
    req1 = plan["REQ-001"]
    assert not plan.untested and req1, "REQ-001 has no criterion but OP-001, UC-001 and SEQ-001 trace to it"
    unit = [c for c in req1 if c.kind == "unit"]
    assert [(c.technique, c.oracle_ref) for c in unit] == [("happy path", "OP-001")]
    assert "TaskService.add(title: str) -> Task" in unit[0].oracle_quote and unit[0].level == "unit"
    rule = [c for c in plan["REQ-002"] if c.kind == "unit"]
    assert [(c.technique, c.oracle_ref, c.refs) for c in rule] == [("negative", "BR-001", ("OP-001", "CLS-001", "BR-001"))], \
        "the rule violated goes to the requirement the rule derives from"
    assert not any("OP-002" in c.refs or "OP-003" in c.refs for cs in plan.values() for c in cs), \
        "abstract operations and interfaces are not unit-tested"
    assert [c.oracle_ref for c in req1 if c.kind == "scenario"] == ["SEQ-001"]


@pytest.mark.req("ENV-40")
def test_a_web_app_gets_system_cases_per_use_case_flow(tmp_path):
    app = tmp_path / "app"
    app.mkdir()
    (app / "main.py").write_text(
        "from fastapi import FastAPI\nfrom pydantic import BaseModel\n\napp = FastAPI()\n\n\n"
        "class TaskIn(BaseModel):\n    title: str\n\n\n"
        "@app.get('/health')\ndef health():\n    return {'status': 'ok'}\n\n\n"
        "@app.post('/tasks', status_code=201)\ndef add(task: TaskIn):\n    return SECRET_BODY\n")
    api = web_api(tmp_path)
    assert "POST /tasks  (task: TaskIn)  status_code=201" in api and "GET /health" in api
    assert "TaskIn(title: str)" in api and "SECRET_BODY" not in api, "routes and models, never the bodies"
    plan = derive_test_plan(_model(), web_api=api)
    system = [c for cs in plan.values() for c in cs if c.kind == "system"]
    assert [(c.requirement, c.oracle_ref, c.level) for c in system] == [
        ("REQ-001", "UC-001", "integration"), ("REQ-002", "UC-001", "integration")], \
        "main flow + the alternative flow, which goes to the requirement of its rule"
    assert all(c.context == api for c in system) and "too long" in system[1].oracle_quote
    assert web_api(tmp_path / "nothing") == ""
    (app / "main.py").write_text("import argparse\n\ndef main():\n    argparse.ArgumentParser().parse_args()\n")
    assert web_api(tmp_path) == "", "a command-line app has no routes: no system cases"


@pytest.mark.req("ENV-40")
def test_scope_limits_the_plan():
    plan = derive_test_plan(_model(), scope={"REQ-002"})
    assert set(plan) == {"REQ-002"} and all(c.requirement == "REQ-002" for c in plan["REQ-002"])
