import json

import pytest

from env.artefacts.store import ArtefactStore
from env.cli import main
from env.orchestrator.headless import drive
from env.orchestrator.runner import RunManager
from tests.fakes import DRAFT, NO_QUESTIONS, QUESTIONS, scripted_llm


@pytest.mark.req("ENV-01", "ENV-02")
def test_scripted_run_answers_questions_and_approves(tmp_path):
    llm, t = scripted_llm(tmp_path, {"requirements.clarify": [QUESTIONS, NO_QUESTIONS], "requirements.draft": [DRAFT]})
    m = RunManager(tmp_path / "home", llm, phases=("P1",))
    run = m.start("rb", "rooms")
    out = drive(m, run, {"answers": [["2 h", None]]})
    assert out.status == "done", out.steps
    assert out.steps[0].startswith("P1.questions: 2 question(s) → answered") and out.steps[-1] == "P1: approve"
    model = ArtefactStore(out.final.values["project_root"]).load()
    assert model.clarifications["CLR-001"].answer == "2 h"


@pytest.mark.req("ENV-05")
def test_scripted_run_stops_at_error_gates(tmp_path):
    bad = json.loads(json.dumps(DRAFT))
    bad["requirements"][0]["description"] = "REQ-099"
    llm, _ = scripted_llm(tmp_path, {"requirements.clarify": [NO_QUESTIONS], "requirements.draft": [bad]})
    m = RunManager(tmp_path / "home", llm, phases=("P1",))
    out = drive(m, m.start("rb", "rooms"))
    assert out.status == "error_gate" and "REQ-099" in out.steps[-1]


@pytest.mark.req("ENV-01")
def test_env_run_cli_in_replay_strict_needs_no_network(tmp_path, monkeypatch, capsys):
    """Record once with the scripted LLM, then `env run` replays it strictly: no key, no network."""
    desc = tmp_path / "small" / "00-input" / "description.md"
    desc.parent.mkdir(parents=True)
    desc.write_text("A to-do list for the terminal.", encoding="utf-8")
    cache = tmp_path / "llm.sqlite"
    from tests.fakes_design import ALL
    from tests.fakes_code import CodeAwareTransport
    llm, _ = scripted_llm(tmp_path, {}, mode="record")
    llm._transport = CodeAwareTransport({"requirements.clarify": [NO_QUESTIONS], "requirements.draft": [DRAFT], **ALL})
    m = RunManager(tmp_path / "rec", llm)
    from tests.fakes_code import WORKING_SERVICE, using
    with using(WORKING_SERVICE):  # recorded with an app whose generated tests pass
        drive(m, m.start("small", desc.read_text(encoding="utf-8")))

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LLM_MODE", "replay-strict")
    monkeypatch.setenv("LLM_CACHE_PATH", str(cache))
    monkeypatch.setenv("LLM_MODEL", "deepseek/deepseek-v4.1-flash-1017")  # replay with the profile it was recorded with
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    assert main(["run", str(desc), "--home", str(tmp_path / "home")]) == 0
    out = capsys.readouterr().out
    assert "REQ-001 [approved] Book a room" in out and ": done" in out
    assert "P2: approve" in out and "CLS-003 [approved] BookingService" in out
    assert "P4: approve" in out
