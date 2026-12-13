"""DesignCritic (ADR 0020): findings about the approved design, every cited ID checked by code."""

import pytest

from env.agents.critic import MAX_FINDINGS, DesignCritic
from tests.fakes import scripted_llm


@pytest.fixture(scope="module")
def designed(tmp_path_factory):
    """The room-booking design after P2 (scripted), as the critic sees it."""
    from env.artefacts.store import ArtefactStore
    from tests.fakes import DRAFT, NO_QUESTIONS
    from tests.fakes_design import ALL
    from tests.orchestrator.test_p2_flow import approve_design
    from tests.orchestrator.test_p1_flow import to_gate
    from env.orchestrator.runner import RunManager
    tmp = tmp_path_factory.mktemp("critic")
    llm, _ = scripted_llm(tmp, {"requirements.clarify": [NO_QUESTIONS], "requirements.draft": [DRAFT],
                                "requirements.check": [{"conflicts": []}], **ALL})
    m = RunManager(tmp / "home", llm, phases=("P1", "P2"))
    run = m.start("Room booking", "Students book rooms.")
    to_gate(m, run, "P1")
    m.resume(run, {"action": "approve"})
    to_gate(m, run, "P2")
    approve_design(m, run)
    m.wait(run)
    return ArtefactStore(m.view(run).values["project_root"]).load()


def finding(**kw):
    return {"kind": "missing_element", "view": "classes", "elements": [], "requirements": [], "why": "x",
            "suggestion": "y", **kw}


@pytest.mark.req("ENV-23", "NFR-01")
def test_findings_cite_only_ids_that_exist(designed, tmp_path):
    llm, t = scripted_llm(tmp_path, {"design.critique": [{"findings": [
        finding(kind="uncovered_requirement", elements=["UC-002", "CLS-099"], requirements=["REQ-003", "REQ-777"],
                why="REQ-003 (fast) is realised nowhere", suggestion="Add a response-time note to Book room"),
        finding(view="nonsense", why="BookingService does everything", kind="unclear_responsibility",
                elements=["CLS-003"])]}]})
    found, warnings, r = DesignCritic(llm).critique(designed, ["COV-REQ REQ-003: no use case"])
    assert [f.elements for f in found] == [["UC-002"], ["CLS-003"]]
    assert found[0].requirements == ["REQ-003"] and found[1].view == ""
    assert any("CLS-099" in w and "REQ-777" in w for w in warnings)
    sent = t.calls[0]["messages"][1]["content"]
    assert "REQ-001" in sent and "CLS-003" in sent and "COV-REQ REQ-003" in sent, "requirements, design, rules"


@pytest.mark.req("ENV-23")
def test_duplicates_and_empty_findings_are_dropped_and_the_list_is_capped(designed, tmp_path):
    many = [finding(elements=["CLS-001"], why=f"problem {i}") for i in range(MAX_FINDINGS + 3)]
    llm, _ = scripted_llm(tmp_path, {"design.critique": [{"findings": [
        finding(elements=["CLS-002"], why="same"), finding(elements=["CLS-002"], why="Same"), finding(why=" "),
        *many]}]})
    found, warnings, _ = DesignCritic(llm).critique(designed, [])
    assert len(found) == MAX_FINDINGS and found[0].why == "same"
    assert any("beyond the first" in w for w in warnings)


@pytest.mark.req("ENV-23")
def test_a_sound_design_may_have_no_findings(designed, tmp_path):
    llm, _ = scripted_llm(tmp_path, {"design.critique": [{"findings": []}]})
    assert DesignCritic(llm).critique(designed, [])[0] == []


@pytest.mark.req("ENV-23", "ENV-06")
def test_plantuml_spellings_and_acceptance_criteria_are_kept(designed, tmp_path):
    # live run 1 Dec: the critic copied aliases like NOD_002 from the PlantUML and cited AC-001 as a requirement
    llm, _ = scripted_llm(tmp_path, {"design.critique": [{"findings": [
        finding(kind="inconsistency", view="deployment", elements=["NOD_002", "CMP_001", "I_BookingAPI"],
                requirements=["AC-001"], why="no client node")]}]})
    found, warnings, _ = DesignCritic(llm).critique(designed, [])
    assert found[0].elements == ["NOD-002", "CMP-001"] and found[0].requirements == ["AC-001"]
    assert warnings == ["inconsistency: unknown ID(s) I_BookingAPI dropped"]


@pytest.mark.req("ENV-23")
def test_finding_key_is_order_independent():
    from env.agents.critic import CritiqueFinding, finding_key
    a = finding_key({"kind": "naming", "elements": ["CLS-002", "CLS-001"], "requirements": ["REQ-001"]})
    b = finding_key(CritiqueFinding(kind="naming", elements=["CLS-001"], requirements=["REQ-001", "CLS-002"], why="x"))
    assert a == b == "naming:CLS-001,CLS-002,REQ-001"


@pytest.mark.req("ENV-23", "NFR-06")
def test_critique_drops_decided_finding(designed, tmp_path):
    llm, t = scripted_llm(tmp_path, {"design.critique": [{"findings": [
        finding(kind="unclear_responsibility", elements=["CLS-003"], why="said again in other words"),
        finding(elements=["CLS-002"], why="new")]}]})
    found, warnings, _ = DesignCritic(llm).critique(designed, [], decided={"unclear_responsibility:CLS-003"})
    assert [f.why for f in found] == ["new"]
    assert any("already decided: unclear_responsibility:CLS-003" in w for w in warnings)
    assert "unclear_responsibility:CLS-003" in t.calls[0]["messages"][1]["content"], "the critic is told"


@pytest.mark.req("ENV-23")
def test_rule_findings_keep_their_rule_in_the_key():
    from env.agents.critic import finding_key
    a = {"kind": "inconsistency", "rule": "SEQ-OP", "elements": ["CLS-001"], "requirements": []}
    b = {"kind": "inconsistency", "rule": "COV-UC", "elements": ["CLS-001"], "requirements": []}
    assert finding_key(a) != finding_key(b)
