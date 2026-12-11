"""Spec D3: when the cause sits in the environment's own code (conftest, merge, a guard), the RepairAgent says so
with the evidence it saw, the system checks that claim, and the repair series stops instead of looping (5 Dec: the
clock-fixture bug was diagnosed in round 4 and then looped, because no answer could say "the environment")."""

import json
from pathlib import Path

import pytest

from env.agents.repair import Remaining, environment_fault_accepted
from tests.orchestrator.test_repair_agent import answer, p5_with_agent

SHOWN = "E   AssertionError: booking in the past\n  clock.now() returned 2026-12-11 (stale module copy)"


@pytest.mark.req("ENV-42")
def test_fault_in_conftest_with_cited_evidence_is_accepted():
    r = Remaining(kind="environment_fault", file="04-tests/conftest.py", reason="fixture re-imports app.clock",
                  evidence="clock.now()   returned 2026-12-11 (stale module copy)")
    assert environment_fault_accepted(r, SHOWN)


@pytest.mark.req("ENV-42")
def test_fault_naming_writable_file_or_uncited_evidence_is_refused():
    shown = "E   KeyError: 'room' raised while booking room 7 at 08:00"
    assert not environment_fault_accepted(Remaining(kind="environment_fault", file="03-code/app/x.py",
                                                    evidence="E   KeyError: 'room' raised while booking"), shown)
    assert not environment_fault_accepted(Remaining(kind="environment_fault", file="04-tests/conftest.py",
                                                    evidence="something the agent invented, not in the output"), shown)
    assert not environment_fault_accepted(Remaining(kind="environment_fault", file="04-tests/conftest.py",
                                                    evidence="KeyError"), shown), "too short to be a citation"


def _cites_failure(messages):
    user = messages[1]["content"]
    failures = user.split("Failing now", 1)[1].split("Requirements with their acceptance criteria", 1)[0]
    line = next(x.strip() for x in failures.splitlines() if len(" ".join(x.split())) >= 40)
    return answer("the fixture is wrong", remaining=[{
        "tests": ["TST-001"], "kind": "environment_fault", "file": "04-tests/conftest.py",
        "reason": "the client fixture hides the app's own startup", "evidence": line}])


@pytest.mark.req("ENV-42", "NFR-06")
def test_accepted_fault_stops_the_series_and_is_logged(tmp_path, monkeypatch):
    m, run, view, t = p5_with_agent(tmp_path, monkeypatch, [_cites_failure, _cites_failure, _cites_failure])
    rep = view.gate["repair"]
    assert len(rep["entries"]) == 1, "the series stops after the round that named an environment fault"
    entry = rep["entries"][0]
    assert entry["environment_fault"]["file"] == "04-tests/conftest.py"
    assert entry["waits"].startswith("environment problem in 04-tests/conftest.py")
    lines = (Path(view.values["project_root"]) / ".env-run" / "environment-faults.jsonl").read_text().splitlines()
    assert len(lines) == 1 and json.loads(lines[0])["file"] == "04-tests/conftest.py"
    assert any(e.get("kind") == "environment_fault" for e in m.events(run))


@pytest.mark.req("ENV-42", "NFR-06")
def test_an_unproven_fault_is_treated_as_unsolved(tmp_path, monkeypatch):
    invented = answer("blame the environment", remaining=[{
        "tests": ["TST-001"], "kind": "environment_fault", "file": "04-tests/conftest.py",
        "reason": "the setup is wrong", "evidence": "a line that never appeared in any output at all"}])
    m, run, view, _ = p5_with_agent(tmp_path, monkeypatch, [invented])
    entry = view.gate["repair"]["entries"][0]
    assert "environment_fault" not in entry
    assert "environment fault not accepted" in entry["groups"][0]["explanation"]


@pytest.mark.req("ENV-42")
@pytest.mark.parametrize("path", ["./03-code/app/services.py", "app/services.py", "03-code/./app/x.py",
                                  "04-tests/../04-tests/test_req_001.py"])
def test_a_file_the_agent_may_write_is_recognised_however_it_is_spelled(path):
    from env.agents.repair import agent_may_write
    assert agent_may_write(path)


@pytest.mark.req("ENV-42")
@pytest.mark.parametrize("path", ["04-tests/conftest.py", "./04-tests/conftest.py", "src/env/agents/test.py",
                                  "03-code/../src/env/x.py"])
def test_an_environment_file_is_not_writable(path):
    from env.agents.repair import agent_may_write
    assert not agent_may_write(path)
