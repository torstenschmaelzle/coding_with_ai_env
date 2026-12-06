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
    assert "POST /tasks  (task: TaskIn [JSON body: json=])  status_code=201" in api and "GET /health" in api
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


def _seq_002():
    """The expense tracker's SEQ-002: a `file` fragment ([valid] / [corrupt]) and a `render` fragment ([no error] /
    [error]) that belong together — a corrupt file is the reason for the error page."""
    m = [Message(id="M1", source="P1", target="P2"),
         Message(id="M2", source="P3", target="P2", kind="return", args="expenses", alt_group="file", alt_guard="[valid]"),
         Message(id="M3", source="P3", target="P2", kind="return", args="DataFileError", alt_group="file",
                 alt_guard="[corrupt]"),
         Message(id="M4", source="P1", target="P2", args="null", alt_group="render", alt_guard="[no error]"),
         Message(id="M5", source="P1", target="P2", args="error_message", alt_group="render", alt_guard="[error]")]
    return SequenceDiagram(id="SEQ-002", name="View expenses", use_case="UC-002", participants=[
        Participant(id="P1", ref="ACT-001"), Participant(id="P2", ref="CLS-001"), Participant(id="P3", ref="CLS-002")],
        messages=m)


@pytest.mark.req("ENV-40")
def test_scenarios_never_combine_a_failure_branch_with_a_normal_one():
    """Live run 2026-12-03: [corrupt] was combined with [no error] (TST-066: a corrupt file shows no error) and
    [error] with [valid] (TST-068) — scenarios that cannot happen; no code could pass both and the rest."""
    from env.testing.derive import _paths
    paths = {label: [x.id for x in msgs] for label, msgs in _paths(_seq_002())}
    assert sorted(paths.values()) == [["M1", "M2", "M4"], ["M1", "M3", "M5"]], paths
    assert any("[corrupt]" in label and "[error]" in label for label in paths), "one path, named by both branches"


@pytest.mark.req("ENV-40")
def test_independent_fragments_still_get_one_path_per_branch():
    from env.testing.derive import _paths
    m = [Message(id="A1", source="P1", target="P2", alt_group="size", alt_guard="[small]"),
         Message(id="A2", source="P1", target="P2", alt_group="size", alt_guard="[large]"),
         Message(id="B1", source="P1", target="P2", alt_group="found", alt_guard="[expense found]"),
         Message(id="B2", source="P1", target="P2", alt_group="found", alt_guard="[not found]")]
    seq = SequenceDiagram(id="SEQ-009", name="x", use_case="UC-001", participants=[
        Participant(id="P1", ref="ACT-001"), Participant(id="P2", ref="CLS-001")], messages=m)
    paths = sorted([x.id for x in msgs] for _, msgs in _paths(seq))
    assert paths == [["A1", "B1"], ["A1", "B2"], ["A2", "B1"]], "[not found] is the failure branch; the others normal"


@pytest.mark.req("ENV-40")
def test_input_checks_fail_one_at_a_time():
    """SEQ-001 of the expense tracker: amount, category and note are checked one after the other; each invalid
    input is its own scenario with the others valid — never all invalid at once."""
    from env.testing.derive import _paths
    m = []
    for g in ("amount", "category", "note"):
        m += [Message(id=f"{g}-ok", source="P1", target="P2", alt_group=g, alt_guard="[valid]"),
              Message(id=f"{g}-bad", source="P1", target="P2", alt_group=g, alt_guard="[invalid]")]
    seq = SequenceDiagram(id="SEQ-001", name="Add", use_case="UC-001", participants=[
        Participant(id="P1", ref="ACT-001"), Participant(id="P2", ref="CLS-001")], messages=m)
    paths = sorted(tuple(x.id for x in msgs) for _, msgs in _paths(seq))
    assert paths == sorted([("amount-ok", "category-ok", "note-ok"), ("amount-bad", "category-ok", "note-ok"),
                            ("amount-ok", "category-bad", "note-ok"), ("amount-ok", "category-ok", "note-bad")])


@pytest.mark.req("ENV-40")
def test_a_missing_file_is_a_normal_start_unless_the_branch_answers_with_an_error():
    """SEQ-004: [file missing] means "start with an empty list" (REQ-012), so the page shows no error."""
    from env.testing.derive import _paths
    m = [Message(id="F1", source="P1", target="P2", alt_group="file", alt_guard="[file exists]"),
         Message(id="F2", source="P1", target="P2", alt_group="file", alt_guard="[file missing]"),
         Message(id="L1", source="P1", target="P2", alt_group="load", alt_guard="[valid]"),
         Message(id="L2", source="P2", target="P1", kind="return", args="DataFileError", alt_group="load",
                 alt_guard="[corrupt]"),
         Message(id="R1", source="P1", target="P2", alt_group="page", alt_guard="[no error]"),
         Message(id="R2", source="P1", target="P2", alt_group="page", alt_guard="[error]")]
    seq = SequenceDiagram(id="SEQ-004", name="Start", use_case="UC-004", participants=[
        Participant(id="P1", ref="ACT-001"), Participant(id="P2", ref="CLS-001")], messages=m)
    paths = sorted(tuple(x.id for x in msgs) for _, msgs in _paths(seq))
    assert paths == sorted([("F1", "L1", "R1"), ("F2", "L1", "R1"), ("F1", "L2", "R2")])


@pytest.mark.req("ENV-40")
def test_the_plan_keeps_every_acceptance_case_and_caps_the_rest_per_requirement(booking, monkeypatch):
    """Room booking run 2026-12-05: 293 planned tests for 14 requirements; each extra one is another chance for a
    test the code cannot pass. Every acceptance criterion keeps its case; the rest is capped (ENV_MAX_TESTS_PER_REQ)."""
    m = booking
    full = derive_test_plan(m)
    monkeypatch.setenv("ENV_MAX_TESTS_PER_REQ", "1")
    capped = derive_test_plan(m)
    for rid, cases in capped.items():
        acs = {a.id for a in m.requirements[rid].acceptance}
        assert {c.oracle_ref for c in cases} >= acs, "every acceptance criterion keeps its case"
        assert len(cases) <= max(1, len(acs))
    assert sum(map(len, capped.values())) < sum(map(len, full.values()))
