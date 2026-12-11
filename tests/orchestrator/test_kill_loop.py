"""Spec D4 in the pipeline: when P5 reaches its gate, the survivors of passing requirements go to the TestAgent, in
up to three rounds; only tests the system proves to catch their fault are added; judged faults leave the
denominator; each round sees why its earlier tests were dropped."""

import re
from pathlib import Path

import pytest

from env.artefacts.store import ArtefactStore
from env.llm.client import LLMClient
from env.llm.config import LLMConfig
from env.orchestrator.runner import RunManager
from tests.fakes import DRAFT, NO_QUESTIONS
from tests.fakes_code import CodeAwareTransport
from tests.fakes_design import ALL
from tests.orchestrator.test_p1_flow import to_gate
from tests.orchestrator.test_p2_flow import approve_through


def kill_answer(judge: bool):
    def answer(messages):
        label = re.findall(r"^FAULT (.+)$", messages[1]["content"], re.M)[0]
        rid = re.search(r"^REQUIREMENT (REQ-\d+)", messages[1]["content"], re.M).group(1)
        test = {"fault": label, "requirement": rid, "criterion": "", "name": "catches it", "body": "assert True",
                "imports": []}
        return {"tests": [] if judge else [test],
                "judged": [{"fault": label, "verdict": "equivalent", "reason": "same behaviour"}] if judge else []}
    return answer


def p5(tmp_path, answer):
    t = CodeAwareTransport({"requirements.clarify": [NO_QUESTIONS], "requirements.draft": [DRAFT],
                            "test.kill": [answer], **ALL})
    llm = LLMClient(LLMConfig(api_key="x", mode="live", cache_path=tmp_path / "llm.sqlite"), t)
    m = RunManager(tmp_path / "home", llm, phases=("P1", "P2", "P4", "P5"), seeded_faults=4)
    run = m.start("Room booking", "Students book rooms.")
    approve_through(m, run, ("P1", "P2", "P4"))
    return m, run, to_gate(m, run, "P5")


@pytest.mark.req("ENV-43", "ENV-44")
def test_kill_loop_adds_a_verified_test_and_raises_score(tmp_path, monkeypatch):
    import env.orchestrator.graph as graph
    monkeypatch.setattr(graph, "verify_kill", lambda *a, **k: (True, ""))
    m, run, view = p5(tmp_path, kill_answer(judge=False))
    kill = view.gate["kill"]
    assert kill["added"] and not kill["dropped"]
    assert kill["after"]["caught"] == kill["before"]["caught"] + len(kill["added"])
    tid, rid = kill["added"][0]["tst"], kill["added"][0]["rid"]
    root = Path(view.values["project_root"])
    assert ArtefactStore(root).load().tests[tid].level == "strength"
    module = (root / "04-tests" / f"test_{rid.lower().replace('-', '_')}.py").read_text()
    assert f"def test_tst{tid.split('-')[1]}_catches_it(" in module and f'trace("{tid}")' in module


@pytest.mark.req("ENV-43", "ENV-44")
def test_an_unproven_test_is_dropped_and_a_judged_fault_leaves_the_denominator(tmp_path, monkeypatch):
    import env.orchestrator.graph as graph
    monkeypatch.setattr(graph, "verify_kill", lambda *a, **k: (False, "passes with the fault: it does not catch it"))
    m, run, view = p5(tmp_path / "a", kill_answer(judge=False))
    kill = view.gate["kill"]
    assert not kill["added"] and "does not catch" in kill["dropped"][0]["reason"]
    m, run, view = p5(tmp_path / "b", kill_answer(judge=True))
    kill = view.gate["kill"]
    assert kill["after"]["equivalent"] == 1 and kill["after"]["total"] == kill["before"]["total"] - 1


@pytest.mark.req("ENV-44", "NFR-06")
def test_a_failed_kill_call_never_blocks_p5(tmp_path):
    def broke(messages):
        raise RuntimeError("model down")
    t = CodeAwareTransport({"requirements.clarify": [NO_QUESTIONS], "requirements.draft": [DRAFT],
                            "test.kill": [broke], **ALL})
    llm = LLMClient(LLMConfig(api_key="x", mode="live", cache_path=tmp_path / "llm.sqlite"), t)
    m = RunManager(tmp_path / "home", llm, phases=("P1", "P2", "P4", "P5"), seeded_faults=4)
    run = m.start("Room booking", "Students book rooms.")
    approve_through(m, run, ("P1", "P2", "P4"))
    view = to_gate(m, run, "P5")
    assert view.gate["gate"] == "P5" and "error" in view.gate["kill"]


@pytest.mark.req("ENV-44", "ENV-03")
def test_the_p5_gate_shows_the_new_test_and_its_fault(tmp_path, monkeypatch):
    import env.orchestrator.graph as graph
    from fastapi.testclient import TestClient
    from env.ui.app import create_app
    monkeypatch.setattr(graph, "verify_kill", lambda *a, **k: (True, ""))
    m, run, view = p5(tmp_path, kill_answer(judge=False))
    tid = view.gate["kill"]["added"][0]["tst"]
    page = TestClient(create_app(m)).get(f"/runs/{run}/panel").text
    assert f"New test {tid} catches" in page


@pytest.mark.req("ENV-43", "ENV-44")
def test_a_dropped_test_goes_back_with_its_reason_and_the_next_round_catches_the_fault(tmp_path, monkeypatch):
    """Tic-tac-toe 2026-12-11: 5 faults survived, one call added 3 tests and dropped 1, and nothing more happened —
    the agent never learned why its test was dropped. Up to three rounds; each sees its earlier tests and why."""
    import env.orchestrator.graph as graph
    verdicts = iter([(False, "passes with the fault: it does not catch it")])
    monkeypatch.setattr(graph, "verify_kill", lambda *a, **k: next(verdicts, (True, "")))
    asked = []

    def answer(messages):
        asked.append(messages[1]["content"])
        return kill_answer(judge=False)(messages)
    m, run, view = p5(tmp_path, answer)
    kill = view.gate["kill"]
    assert len(asked) >= 2 and kill["rounds"] == len(asked)
    assert "does not catch it" in asked[1] and "assert True" in asked[1], "round 2 sees the dropped test and why"
    assert kill["added"] and kill["dropped"][0]["reason"].startswith("passes with the fault")
